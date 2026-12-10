"""Reading, validating and saving forms, including inline rows."""

import hashlib
import re
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session, object_session

from .fields import parse, to_input

PARSE_ERRORS = {
    "integer": "Enter a whole number.",
    "number": "Enter a number.",
    "decimal": "Enter a number.",
    "date": "Enter a valid date.",
    "datetime": "Enter a valid date and time.",
    "time": "Enter a valid time.",
    "uuid": "Enter a valid UUID.",
    "json": "Enter valid JSON.",
    "interval": "Use the format D HH:MM:SS.",
    "enum": "Choose one of the options.",
    "choice": "Choose one of the options.",
}


class ValidationError(Exception):
    """Raise from hooks and actions: ``ValidationError({"field": "msg"})``.

    Use the key ``""`` for a form-wide error.
    """

    def __init__(self, errors: dict[str, str] | str):
        self.errors = {"": errors} if isinstance(errors, str) else errors
        super().__init__(self.errors)


def fingerprint(field: Any, value: Any) -> str:
    """Digest of what a form control showed, or of what came back from it.

    A field whose submitted value matches what the user was shown was not edited by them, so it is
    left alone even if somebody else changed it in the meantime.
    """
    if field.kind == "relation":
        ids = [item["id"] if isinstance(item, dict) else item for item in value]
        text = "\x00".join(sorted(i for i in ids if i))
    else:
        try:  # browsers may reformat dates and numbers; compare the canonical form
            text = to_input(field, parse(field, value))
        except ValueError:
            text = value
    return hashlib.sha256(text.encode()).hexdigest()[:20]


class FormMixin:
    if TYPE_CHECKING:  # attributes come from ModelView

        def __getattr__(self, name: str) -> Any: ...

    def is_readonly(self, name: str, created: bool) -> bool:
        field = self.fields[name]
        return field.readonly or name in self.readonly_fields or (not created and name in self.pk_names)

    def forget_files(self, request: Any, obj: Any, names: Any = None) -> None:
        """Queue stored files of ``obj`` for deletion after the commit."""
        for name, storage in self.file_fields.items():
            if (names is None or name in names) and storage.delete_orphaned and (stored := getattr(obj, name)):
                request.state.orphans.append((storage, stored))

    def form_values(self, obj: Any, only: list[str] | None = None, request: Any = None) -> dict[str, Any]:
        """Initial widget values: strings, or lists of options for relations."""
        values: dict[str, Any] = {}
        for name in only or self.form_fields:
            field = self.fields[name]
            value = getattr(obj, name) if obj is not None else None
            if field.kind == "relation":
                items = value if field.multiple else [value]
                found = [i for i in (items or []) if i is not None]
                if request is not None and obj is not None:
                    found = self.admin.visible(object_session(obj), request, found)
                values[name] = [self.option(i) for i in found]
            else:
                if obj is None:
                    attr = self.mapper.column_attrs.get(name)
                    default = getattr(attr.columns[0], "default", None) if attr is not None else None
                    if field.default is not None:
                        value = field.default() if callable(field.default) else field.default
                    elif default is not None and default.is_scalar:
                        value = default.arg
                values[name] = to_input(field, value)
        return values

    def _related_object(self, session: Session, request: Any, field: Any, object_id: str) -> Any:
        obj = self.related_view(field.target).get_object(session, request, object_id)
        if obj is None:
            raise ValueError("selected record does not exist")
        return obj

    def _visible(self, name: str, form: Any, initial: dict | None, prefix: str) -> bool:
        """Whether a conditional field is shown for the submitted values."""
        condition = self.fields[name].condition
        if condition is None:
            return True
        other, expected = condition
        current = form.get(prefix + other)
        if current is None:
            current = (initial or {}).get(other, "")
        return current in expected

    def collect(
        self,
        session: Session,
        request: Any,
        obj: Any,
        form: Any,
        written: list,
        prefix: str = "",
        only: list[str] | None = None,
    ) -> tuple[dict, dict]:
        """Validate submitted values. Returns ``(changes, errors)`` without touching ``obj``."""
        created = obj is None
        initial: dict[str, Any] = {} if created else self.form_values(obj, request=request)
        data: dict[str, Any] = {}
        errors: dict[str, str] = {}
        required_text = self.t("This field is required.")
        for name in only or self.form_fields:
            field, key = self.fields[name], prefix + name
            if self.is_readonly(name, created):
                continue
            required = field.required and self._visible(name, form, initial, prefix)
            try:
                shown = form.get("_was-" + key) if not created else None
                if shown:
                    submitted = form.getlist(key) if field.kind == "relation" else form.get(key)
                    if submitted is not None:
                        mine = fingerprint(field, submitted)
                        if mine == shown:
                            continue
                        current = fingerprint(field, initial[name])
                        if current != shown and current != mine:
                            request.state.conflicts.add(key)
                            now = initial[name]
                            if field.kind == "relation":
                                now = ", ".join(item["label"] for item in now)
                            errors[key] = self.t(
                                "Changed by someone else, now: {value}. Save again to overwrite.",
                                value=str(now)[:100] or "-",
                            )
                            continue
                if field.kind == "relation":
                    ids = [i for i in form.getlist(key) if i]
                    if not created and ids == [o["id"] for o in initial[name]]:
                        continue
                    related = [self._related_object(session, request, field, i) for i in ids]
                    if required and not related:
                        errors[key] = required_text
                    elif field.multiple:
                        if obj is not None:  # keep links to records this user cannot see
                            current_items = list(getattr(obj, name))
                            seen = self.admin.visible(session, request, current_items)
                            related += [i for i in current_items if i not in seen and i not in related]
                        collection = self.mapper.relationships[name].collection_class
                        data[name] = set(related) if collection is set else related
                    else:
                        data[name] = related[0] if related else None
                    continue
                if field.kind == "file":
                    upload = form.get(key)
                    if getattr(upload, "filename", ""):
                        storage = self.file_fields[name]
                        data[name] = storage.save(upload)
                        written.append((storage, data[name]))
                    elif form.get(key + "__clear") and field.nullable:
                        data[name] = None
                    elif required and not (initial and initial[name]):
                        errors[key] = required_text
                    continue
                if key not in form:
                    if created and required:
                        errors[key] = required_text
                    continue
                raw = form[key]
                if field.kind == "password":
                    if raw:
                        data[name] = self.password_fields[name](raw)
                    elif created and required:
                        errors[key] = required_text
                    continue
                # Untouched inputs are not reassigned: no precision loss, no spurious updates.
                if not created and raw.replace("\r\n", "\n") == initial[name]:
                    continue
                if raw == "" and created and field.has_default:
                    continue
                try:
                    value = parse(field, raw)
                except ValueError as exc:
                    message = PARSE_ERRORS.get(field.kind)
                    errors[key] = self.t(message) if message else self.t("Invalid value: {error}", error=exc)
                    continue
                if value not in (None, "", []):
                    for check in field.validators:
                        check(value)
                if required and value in (None, "", []):
                    errors[key] = required_text
                elif value is None and not field.nullable:
                    if field.condition is None or self._visible(name, form, initial, prefix):
                        errors[key] = self.t("This field cannot be empty.")
                elif field.max_length and isinstance(value, str) and len(value) > field.max_length:
                    errors[key] = self.t("At most {n} characters.", n=field.max_length)
                else:
                    data[name] = value
            except ValueError as exc:
                errors[key] = self.t("Invalid value: {error}", error=self.t(str(exc)))
        return data, errors

    def refill(self, session: Session, request: Any, values: dict, form: Any, created: bool, prefix: str = "") -> dict:
        """Put what the user typed back into the form after a failed save."""
        for name in self.form_fields:
            field, key = self.fields[name], prefix + name
            if self.is_readonly(name, created) or field.kind in ("file", "password"):
                continue
            if field.kind == "relation":
                view = self.related_view(field.target)
                chosen = [view.get_object(session, request, i) for i in form.getlist(key) if i]
                values[name] = [self.option(o) for o in chosen if o is not None]
            elif key in form:
                values[name] = form[key]
        return values

    def describe_changes(self, obj: Any, data: dict) -> dict:
        """``{label: [old, new]}`` for the history page. Call before applying ``data``."""
        changes = {}
        for name, value in data.items():
            field = self.fields[name]
            if field.kind == "password":
                changes[field.label] = ["••••••", "••••••"]
                continue

            def text(item: Any, field: Any = field) -> str:
                if field.kind == "relation":
                    items = item if field.multiple else [item]
                    return ", ".join(self.admin.label_for(i) for i in (items or []) if i is not None)
                return "" if item is None else to_input(field, item)

            old = text(getattr(obj, name)) if obj is not None else ""
            changes[field.label] = [old[:500], text(value)[:500]]
        return changes

    def save(
        self, session: Session, request: Any, object_id: str | None, form: Any, written: list | None = None
    ) -> str:
        """Create or update from submitted form data. Returns the object id."""
        written = [] if written is None else written
        created = object_id is None
        obj = None if created else self.get_object(session, request, object_id)
        if not created and obj is None:
            raise ValidationError(self.t("The record no longer exists."))
        data, errors = self.collect(session, request, obj, form, written)
        rows_by_inline = []
        for inline in self.inlines:
            if inline.has_permission(request, "view"):
                rows, row_errors = inline.collect_rows(session, request, obj, form, written)
                rows_by_inline.append((inline, rows))
                errors.update(row_errors)
        if errors:
            raise ValidationError(errors)
        changes = self.describe_changes(obj, data)
        for inline, rows in rows_by_inline:
            if any(item is None or values is None or values or nested for item, values, nested in rows):
                changes[inline.name_plural] = ["", self.t("Changed rows: {n}", n=len(rows))]
        if created:
            obj = self.model()
        else:
            self.forget_files(request, obj, data)
        for name, value in data.items():
            setattr(obj, name, value)
        self.before_save(session, obj, data, created, request)
        if created:
            session.add(obj)
        for inline, rows in rows_by_inline:
            inline.apply(session, request, obj, rows)
        session.flush()
        self.after_save(session, obj, created, request)
        session.flush()
        if created or changes:
            self.admin.record(
                session, request, self, "create" if created else "update", self.object_id(obj), self.label(obj), changes
            )
        return self.object_id(obj)

    def update_selected(self, session: Session, request: Any, ids: list[str], names: list[str], form: Any) -> int:
        """Give every selected record the same values for ``names``. All or nothing."""
        count = 0
        for object_id in ids:
            obj = self.get_object(session, request, object_id)
            if obj is None:
                continue
            data, errors = self.collect(session, request, obj, form, [], "bulk-", names)
            if errors:
                raise ValidationError({k.removeprefix("bulk-"): v for k, v in errors.items()})
            changes = self.describe_changes(obj, data)
            for name, value in data.items():
                setattr(obj, name, value)
            self.before_save(session, obj, data, False, request)
            session.flush()
            self.after_save(session, obj, False, request)
            self.admin.record(session, request, self, "update", object_id, self.label(obj), changes)
            count += 1
        return count

    def update_rows(self, session: Session, request: Any, form: Any) -> int:
        """Save ``list_editable`` cells. All rows or none."""
        errors: dict[str, str] = {}
        pending = []
        for key in form:
            match = re.fullmatch(r"edit-(\d+)-_id", key)
            if not match:
                continue
            prefix = f"edit-{match.group(1)}-"
            obj = self.get_object(session, request, form[key])
            if obj is None:
                errors[""] = self.t("The record no longer exists.")
                continue
            data, row_errors = self.collect(session, request, obj, form, [], prefix, self.list_editable)
            errors.update({k: f"{self.label(obj)}: {v}" for k, v in row_errors.items()})
            if data:
                pending.append((obj, data))
        if errors:
            raise ValidationError(errors)
        for obj, data in pending:
            self.forget_files(request, obj, data)
            changes = self.describe_changes(obj, data)
            for name, value in data.items():
                setattr(obj, name, value)
            self.before_save(session, obj, data, False, request)
            session.flush()
            self.after_save(session, obj, False, request)
            self.admin.record(session, request, self, "update", self.object_id(obj), self.label(obj), changes)
        return len(pending)
