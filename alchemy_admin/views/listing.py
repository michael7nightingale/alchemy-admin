"""List queries: search, filters, sorting, cells and pages."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,assignment,call-arg,index,misc,operator,type-var,union-attr,var-annotated"

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sqlalchemy import Select, String, and_, cast, func, or_, select
from sqlalchemy.orm import Session, object_session, selectinload

from ..fields import humanize, to_input
from ..forms import fingerprint
from ..sanitize import strip_tags
from ..storage import IMAGES
from .common import escape_like
from .options import ViewOptions


class ListMixin(ViewOptions):
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

    def _search_clause(self, path: str, pattern: str, request: Any = None) -> Any:
        head, _, tail = path.partition(".")
        attr = getattr(self.model, head)
        if not tail:
            return cast(attr, String).ilike(pattern, escape="\\")
        target = attr.property.mapper.class_
        inner = cast(getattr(target, tail), String).ilike(pattern, escape="\\")
        view = self.admin.view_for(target) if request is not None and self.admin else None
        if view is not None and view.restricted and (where := view.get_query(request).whereclause) is not None:
            inner = and_(inner, where)
        return attr.any(inner) if attr.property.uselist else attr.has(inner)

    def search_query(self, stmt: Select, q: str, request: Any = None) -> Select:
        if q and self.search_fields:
            pattern = f"%{escape_like(q)}%"
            stmt = stmt.where(or_(*[self._search_clause(p, pattern, request) for p in self.search_fields]))
        return stmt

    def filtered_query(self, request: Any, params: Mapping[str, str]) -> Select:
        stmt = self.search_query(self.get_query(request), params.get("q", "").strip(), request)
        if self.list_tabs:
            index = params.get("tab", "0")
            if index.isdigit() and int(index) < len(self.list_tabs) and (change := self.list_tabs[int(index)][1]):
                stmt = change(stmt)
        for item in self.filters:
            stmt = item.apply(self, stmt, params)
        return stmt

    def eager(self, stmt: Select) -> Select:
        """Load relations shown in the list in one query each, unless ``get_query`` chose loaders."""
        if stmt._with_options:
            return self.load_forbidden(stmt)
        subtitles = [c.subtitle for c in self.columns.values() if c.subtitle]
        names = {n.partition(".")[0] for n in [*self.list_display, *self.list_details, *subtitles]}
        relations = [
            selectinload(getattr(self.model, r.key))
            for r in self.mapper.relationships
            if r.key in names and r.lazy in ("select", True)
        ]
        return self.load_forbidden(stmt.options(*relations) if relations else stmt)

    def load_forbidden(self, stmt: Select) -> Select:
        """Relations declared ``lazy="raise"`` that the admin shows have to be loaded up front."""
        shown = {n.partition(".")[0] for n in [*self.list_display, *self.list_details, *(self.form_fields or ())]}
        relations = [
            selectinload(getattr(self.model, r.key))
            for r in self.mapper.relationships
            if r.key in shown and r.lazy in ("raise", "raise_on_sql")
        ]
        return stmt.options(*relations) if relations else stmt

    def sorted_query(self, stmt: Select, sort: str) -> Select:
        keys = [sort] if sort and sort.lstrip("-") in self.sortable else self.ordering
        if not keys and self.ordering_field:
            keys = [self.ordering_field]
        order = []
        for key in keys:
            attr = getattr(self.model, key.lstrip("-"))
            order.append(attr.desc() if key.startswith("-") else attr.asc())
        order += [getattr(self.model, n) for n in self.pk_names]
        return stmt.order_by(None).order_by(*order)

    @property
    def sortable(self) -> set[str]:
        columns = {n for n in self.list_display if n in self.fields and self.fields[n].kind != "relation"}
        hybrids = {
            n
            for n in self.list_display
            if n not in self.fields and not hasattr(type(self), n) and hasattr(getattr(self.model, n, None), "asc")
        }
        return {n for n in columns | hybrids if n not in self.columns or self.columns[n].sortable}

    def column_label(self, name: str) -> str:
        if (column := self.columns.get(name)) and column.label:
            return column.label
        if name in self.labels:
            return self.labels[name]
        if name in self.fields:
            return self.fields[name].label
        meta = getattr(getattr(type(self), name, None), "_display", None)
        return (meta and meta["label"]) or humanize(name.replace(".", " "))

    def _boolean_cell(self, value: Any) -> dict:
        return {"kind": "boolean", "value": bool(value), "text": self.t("yes" if value else "no")}

    def cell(self, obj: Any, name: str, request: Any = None) -> dict:
        """Data for one list cell, with the ``ListColumn`` styling applied."""
        cell = self._cell(obj, name, request)
        column = self.columns.get(name)
        field = self.fields.get(name)
        style = column.style if column else None
        if style is None and field is not None:
            if field.kind == "file" and cell["text"].lower().endswith(IMAGES):
                style = "image"
            elif field.style in ("email", "url", "color"):
                style = "link" if field.style == "url" else field.style
        if column and column.badge is not None:
            colors = {str(getattr(k, "value", k)): v for k, v in column.badge.items()}
            cell = {"kind": "badge", "text": cell["text"], "color": colors.get(cell["text"], "gray")}
        if column and cell["kind"] != "empty":
            value = getattr(obj, name, None) if "." not in name else None
            if column.format is not None and value is not None and not callable(value):
                cell["text"] = column.format(value) if callable(column.format) else column.format.format(value)
            elif style == "money" and value is not None:
                cell["text"] = f"{value:,.2f}"
            elif style == "number" and value is not None:
                cell["text"] = f"{value:,}"
            cell["text"] = f"{column.prefix}{cell['text']}{column.suffix}"
            if column.subtitle:
                cell["subtitle"] = self._cell(obj, column.subtitle, request)["text"]
        align = column.align if column else None
        cell["align"] = align or ("right" if style in ("money", "number") else "")
        if style and cell["kind"] != "empty":
            cell["style"] = style
            if style == "progress":
                try:
                    share = float(getattr(obj, name)) / (column.max_value if column else 100)
                except (TypeError, ValueError):
                    share = 0
                cell["percent"] = max(0, min(100, round(share * 100)))
            elif style == "link" and cell["text"].lower().startswith(("http://", "https://")):
                cell["href"] = cell["text"]
            elif style == "email":
                cell["href"] = "mailto:" + cell["text"]
            elif style == "color" and not re.fullmatch(r"#[0-9a-fA-F]{3,8}", cell["text"]):
                del cell["style"]
        return cell

    def _shown(self, value: Any, request: Any) -> Any:
        """None for a related record that is hidden from this user."""
        if request is None or value is None or not hasattr(value, "_sa_instance_state"):
            return value
        return value if self.admin.visible(object_session(value), request, [value]) else None

    def _cell(self, obj: Any, name: str, request: Any = None) -> dict:
        field = self.fields.get(name)
        if name in self.formatters:
            return {"kind": "text", "text": str(self.formatters[name](obj))}
        meta = getattr(getattr(type(self), name, None), "_display", None)
        if meta:
            value = getattr(self, name)(obj)
            if meta["boolean"]:
                return self._boolean_cell(value)
            if meta["badge"] is not None:
                return {"kind": "badge", "text": str(value), "color": meta["badge"].get(value, "gray")}
        else:
            value = obj
            for part in name.split("."):
                value = getattr(value, part, None) if value is not None else None
                value = self._shown(value, request)
            if callable(value):
                value = value()
        if value is None or (field and field.multiple and not value):
            return {"kind": "empty", "text": ""}
        if field is None:
            if isinstance(value, bool):
                return self._boolean_cell(value)
            return {"kind": "text", "text": str(value)}
        if field.kind == "password":
            return {"kind": "text", "text": "••••••"}
        if field.kind == "relation":
            items = list(value) if field.multiple else [value]
            if request is not None:
                items = self.admin.visible(object_session(obj), request, items)
            if not items:
                return {"kind": "empty", "text": ""}
            labels = [self.admin.label_for(i) for i in items]
            return {"kind": "chips", "items": labels, "text": ", ".join(labels)}
        if field.kind == "boolean":
            return self._boolean_cell(value)
        text = to_input(field, value)
        if field.kind == "richtext":
            text = strip_tags(text)
        elif field.kind == "datetime":
            text = text.replace("T", " ")
        elif field.kind == "enum":
            text = dict(field.choices).get(text, text)
        colors = self.badges.get(name)
        if colors is not None or field.kind == "enum":
            return {"kind": "badge", "text": text, "color": (colors or {}).get(text, "gray")}
        return {"kind": field.kind, "text": text}

    def fetch_page(self, session: Session, request: Any, params: Mapping[str, str]) -> dict:
        stmt = self.filtered_query(request, params)
        try:
            page = max(int(params.get("page", 1)), 1)
        except ValueError:
            page = 1
        total = None
        if self.show_total:
            total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
            pages = max(1, -(-total // self.per_page))
            page = min(page, pages)
        stmt = self.eager(self.sorted_query(stmt, params.get("sort", "")))
        extra = 0 if self.show_total else 1  # one more row tells whether there is a next page
        found = session.scalars(stmt.limit(self.per_page + extra).offset((page - 1) * self.per_page))
        objects = list(found.unique())
        if not self.show_total:
            pages = page + (len(objects) > self.per_page)
            objects = objects[: self.per_page]
        editable = self.list_editable if self.has_permission(request, "edit") else []
        rows = []
        for obj in objects:
            row = {
                "id": self.object_id(obj),
                "cells": [self.cell(obj, n, request) for n in self.list_display],
                "details": [(self.column_label(n), self.cell(obj, n, request)["text"]) for n in self.list_details],
                "widgets": self.form_values(obj, only=editable, request=request) if editable else {},
            }
            row["was"] = {n: fingerprint(self.fields[n], row["widgets"][n]) for n in editable}
            rows.append(row)
        return {"rows": rows, "total": total, "page": page, "pages": pages}

    def reorder(self, session: Session, request: Any, ids: list[str], page: int) -> None:
        objects = [o for i in ids[: self.per_page] if (o := self.get_object(session, request, i)) is not None]
        start = (max(page, 1) - 1) * self.per_page
        for position, obj in enumerate(objects, start):
            setattr(obj, self.ordering_field, position)
