"""Inline: editable one-to-many rows inside the parent form."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,assignment,call-arg,index,misc,operator,type-var,union-attr"

import re
from typing import Any

from sqlalchemy.orm import Session, with_parent

from ..config import (
    FieldRef,
)
from .common import ModelT
from .model import ModelView


class Inline(ModelView[ModelT]):
    """Editable one-to-many rows inside the parent form."""

    relation: FieldRef  # the one-to-many on the parent: Product.variants or "variants"
    stacked = False  # one block per row instead of a table

    def attach(self, parent: ModelView) -> None:
        self.parent = parent
        self._check_owner("relation", parent.model)
        self.relation = parent.ref(self.relation, "inlines")
        rel = parent.mapper.relationships[self.relation]
        if rel.direction.name != "ONETOMANY" or not rel.uselist or rel.mapper.class_ is not self.model:
            raise ValueError(f"{self.relation} is not a one-to-many to {self.model.__name__}")
        if self.inlines:
            self.stacked = True  # a table row cannot hold another table
            if any(child.file_fields for child in self.inlines):
                raise ValueError("file fields are supported in the first level of inlines only")
        remote = set(rel.remote_side)
        back = {
            r.key
            for r in self.mapper.relationships
            if r.direction.name == "MANYTOONE" and set(r.local_columns) <= remote
        }
        # The key pointing at the parent is filled by the relationship, with or without a backref.
        table_columns = set(self.mapper.columns)
        back |= {self.mapper.get_property_by_column(c).key for c in remote if c in table_columns}
        self.form_fields = [n for n in self.form_fields if n not in back]
        parent.form_fields = [n for n in parent.form_fields if n != self.relation]
        parent.tabs = [
            (
                title,
                [(section, [[n for n in line if n != self.relation] for line in lines]) for section, lines in parts],
            )
            for title, parts in parent.tabs
        ]

    def children(self, session: Session, request: Any, parent_obj: Any) -> list:
        if parent_obj is None:
            return []
        owned = with_parent(parent_obj, getattr(self.parent.model, self.relation))
        order = [getattr(self.model, n) for n in ([self.ordering_field] if self.ordering_field else self.pk_names)]
        stmt = self.get_query(request).where(owned).order_by(None).order_by(*order)
        return list(session.scalars(stmt).unique())

    def _blank(self, form: Any, prefix: str) -> bool:
        initial = self.form_values(None)
        for name in self.form_fields:
            kind = self.fields[name].kind
            if kind == "relation":
                if any(form.getlist(prefix + name)):
                    return False
            elif kind == "file":
                if getattr(form.get(prefix + name), "filename", ""):
                    return False
            elif form.get(prefix + name, "") not in ("", initial[name]):
                return False
        return True

    def row_prefix(self, prefix: str, index: str) -> str:
        return f"{prefix}inline-{self.relation}-{index}-"

    def row_indexes(self, form: Any, prefix: str = "") -> list[str]:
        pattern = re.compile(rf"{re.escape(prefix)}inline-{re.escape(self.relation)}-(\d+)-_id")
        found = {m.group(1) for key in form if (m := pattern.fullmatch(key))}
        return sorted(found, key=int)

    def collect_rows(
        self, session: Session, request: Any, parent_obj: Any, form: Any, written: list, prefix: str = ""
    ) -> tuple[list, dict]:
        """Rows as ``(obj, changes, nested)``; ``changes`` is None for a row to delete."""
        existing = {self.object_id(o): o for o in self.children(session, request, parent_obj)}
        rows: list = []
        errors: dict[str, str] = {}
        for index in self.row_indexes(form, prefix):
            row = self.row_prefix(prefix, index)
            row_id = form[row + "_id"]
            obj = existing.get(row_id)
            if row_id and obj is None:
                errors[""] = self.t("The record no longer exists.")
                continue
            if form.get(row + "_delete"):
                if obj is not None and self.has_permission(request, "delete"):
                    rows.append((obj, None, []))
                continue
            if not self.has_permission(request, "edit" if obj is not None else "create"):
                continue
            nested = []
            for child in self.inlines:
                if child.has_permission(request, "view"):
                    child_rows, child_errors = child.collect_rows(session, request, obj, form, written, row)
                    nested.append((child, child_rows))
                    errors.update(child_errors)
            if obj is None and self._blank(form, row) and not any(r for _, r in nested):
                continue
            data, row_errors = self.collect(session, request, obj, form, written, row)
            errors.update(row_errors)
            rows.append((obj, data, nested))
        return rows, errors

    def apply(self, session: Session, request: Any, parent_obj: Any, rows: list) -> None:
        collection = getattr(parent_obj, self.relation)
        for obj, data, nested in rows:
            if data is None:
                self.before_delete(session, obj, request)
                self.forget_files(request, obj)
                # Doing both breaks the flush when the row has unloaded children of its own.
                if self.parent.mapper.relationships[self.relation].cascade.delete_orphan:
                    collection.remove(obj)
                else:
                    session.delete(obj)
                continue
            created = obj is None
            if created:
                obj = self.model()
            else:
                self.forget_files(request, obj, data)
            for name, value in data.items():
                setattr(obj, name, value)
            if created:
                (collection.add if isinstance(collection, set) else collection.append)(obj)
            self.before_save(session, obj, data, created, request)
            for child, child_rows in nested:
                child.apply(session, request, obj, child_rows)
