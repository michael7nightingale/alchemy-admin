"""CSV/JSON export and CSV import. All functions run inside ``Database.run``."""

# View attributes are normalized to plain names at startup, see views.py.
# mypy: disable-error-code="arg-type,index,misc,operator,union-attr"

import csv
import io
import json
from typing import Any

from sqlalchemy.orm import Session

from .forms import ValidationError
from .views import ModelView


def _csv_safe(value: str) -> str:
    """Stop spreadsheets from running a cell as a formula."""
    if value.startswith(("=", "+", "@", "\t", "\r")) or (value.startswith("-") and not value[1:2].isdigit()):
        return "'" + value
    return value


def _export_value(view: ModelView, obj: Any, name: str, request: Any) -> str:
    cell = view._cell(obj, name, request)  # raw values, so that a file can be imported back
    if cell["kind"] == "boolean":
        return "true" if cell["value"] else "false"
    if cell["kind"] == "chips":
        return "; ".join(cell["items"])
    return cell["text"]


def export(view: ModelView, session: Session, request: Any, params: Any, fmt: str) -> str:
    stmt = view.eager(view.sorted_query(view.filtered_query(request, params), params.get("sort", "")))
    names = view.list_display
    if view.can_import:  # include the key so the file can be re-imported as updates
        names = [n for n in view.pk_names if n not in names] + list(names)
    objects = session.scalars(stmt.limit(view.export_limit)).unique()
    rows = [[_export_value(view, obj, n, request) for n in names] for obj in objects]
    if fmt == "json":
        return json.dumps([dict(zip(names, row, strict=False)) for row in rows], ensure_ascii=False, indent=2)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([view.column_label(n) for n in names])
    writer.writerows([_csv_safe(v) for v in row] for row in rows)
    return "﻿" + buffer.getvalue()


class _RowForm(dict):
    """Makes a CSV row look like submitted form data."""

    def getlist(self, key: str) -> list[str]:
        return [part.strip() for part in self.get(key, "").split(";") if part.strip()]


def _relation_id(view: ModelView, session: Session, request: Any, name: str, value: str) -> str:
    """Accept either a primary key or the exact label of the related record."""
    field = view.fields[name]
    related = view.related_view(field.target)
    if related.get_object(session, request, value) is not None:
        return value
    matches = [o for o in view.options(session, request, field, value) if o["label"] == value]
    return matches[0]["id"] if len(matches) == 1 else value


def import_csv(view: ModelView, session: Session, request: Any, text: str) -> tuple[int, int]:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if not header:
        raise ValidationError(view.t("The file is empty."))
    known = {n.lower(): n for n in [*view.pk_names, *view.form_fields]}
    known.update({view.fields[n].label.lower(): n for n in view.form_fields})
    columns = [known.get(h.strip().lower()) for h in header]
    present = [n for n in view.form_fields if n in columns and view.fields[n].kind != "file"]
    if not present:
        raise ValidationError(view.t("No known columns in the file."))
    created = updated = 0
    errors: list[str] = []
    for line, cells in enumerate(reader, start=2):
        if line - 1 > view.import_limit:
            raise ValidationError(view.t("Too many rows."))
        if not any(cells):
            continue
        row = _RowForm({n: c.strip() for n, c in zip(columns, cells, strict=False) if n})
        for name in present:
            field = view.fields[name]
            if field.kind == "relation":
                row[name] = ";".join(_relation_id(view, session, request, name, v) for v in row.getlist(name))
            elif field.kind == "enum":
                row[name] = next((k for k, v in field.choices if v == row.get(name)), row.get(name, ""))
        obj = None
        if len(view.pk_names) == 1 and row.get(view.pk_names[0]):
            obj = view.get_object(session, request, row[view.pk_names[0]])
        is_new = obj is None
        if not view.has_permission(request, "create" if is_new else "edit"):
            raise ValidationError(view.t("You do not have permission to do this"))
        only = list(present)
        if is_new:  # a natural key is part of the form; missing required fields must be reported
            only += [n for n in view.form_fields if n not in only and view.fields[n].required]
        data, row_errors = view.collect(session, request, obj, row, [], only=only)
        if row_errors:
            detail = "; ".join(f"{k}: {v}" for k, v in row_errors.items())
            errors.append(view.t("Line {line}: {detail}", line=line, detail=detail))
            if len(errors) >= 20:
                break
            continue
        if is_new:
            obj = view.model()
        for name, value in data.items():
            setattr(obj, name, value)
        view.before_save(session, obj, data, is_new, request)
        if is_new:
            session.add(obj)
        session.flush()
        view.after_save(session, obj, is_new, request)
        view.admin.record(session, request, view, "import", view.object_id(obj), view.label(obj))
        created += is_new
        updated += not is_new
    if errors:
        raise ValidationError("\n".join(errors))
    return created, updated
