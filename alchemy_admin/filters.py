"""List filters. Subclass ``Filter`` for custom ones."""

import contextlib
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Select, String, and_, cast, or_

from .fields import column_field, parse


def values_of(params: Any, key: str) -> list[str]:
    raw = params.getlist(key) if hasattr(params, "getlist") else [params.get(key, "")]
    return [v for v in raw if v != ""]


class Filter:
    """Custom filter: set ``choices`` and implement ``apply_values``."""

    template = "choices"  # choices boolean range text relation
    input_type = "text"
    choices: list[tuple[str, str]] = []

    def __init__(self, name: Any, label: str = "", choices: list[tuple[str, str]] | None = None):
        """``name`` is a field name or a mapped attribute such as ``User.email``."""
        self.name = name
        self.label = label
        if choices is not None:
            self.choices = choices

    @property
    def keys(self) -> list[str]:
        return [f"f_{self.name}"]

    def active(self, params: Any) -> bool:
        return any(values_of(params, k) for k in self.keys)

    def get_choices(self, view: Any, session: Any, request: Any) -> list[tuple[str, str]]:
        return self.choices

    def apply(self, view: Any, stmt: Select, params: Any) -> Select:
        values = values_of(params, f"f_{self.name}")
        return self.apply_values(view, stmt, values) if values else stmt

    def apply_values(self, view: Any, stmt: Select, values: list[str]) -> Select:
        return stmt


class ChoiceFilter(Filter):
    def get_choices(self, view: Any, session: Any, request: Any) -> list[tuple[str, str]]:
        return self.choices or view.fields[self.name].choices

    def apply_values(self, view: Any, stmt: Select, values: list[str]) -> Select:
        field = view.fields[self.name]
        if field.kind not in ("enum", "choice"):
            field = column_field(self.name, view.mapper.column_attrs[self.name].columns[0])
        parsed = []
        for value in values:
            with contextlib.suppress(ValueError):
                parsed.append(parse(field, value))
        return stmt.where(getattr(view.model, self.name).in_(parsed)) if parsed else stmt


class BooleanFilter(Filter):
    template = "boolean"

    def apply_values(self, view: Any, stmt: Select, values: list[str]) -> Select:
        return stmt.where(getattr(view.model, self.name).is_(values[0] == "1"))


class TextFilter(Filter):
    template = "text"

    def apply_values(self, view: Any, stmt: Select, values: list[str]) -> Select:
        text = values[0].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return stmt.where(cast(getattr(view.model, self.name), String).ilike(f"%{text}%", escape="\\"))


class RangeFilter(Filter):
    """Numbers, dates and datetimes: ``from`` and ``to``, both inclusive."""

    template = "range"

    @property
    def keys(self) -> list[str]:
        return [f"f_{self.name}_from", f"f_{self.name}_to"]

    def apply(self, view: Any, stmt: Select, params: Any) -> Select:
        field = view.fields[self.name]
        attr = getattr(view.model, self.name)
        for key, is_start in zip(self.keys, (True, False), strict=False):
            raw = params.get(key, "")
            if not raw:
                continue
            try:
                if field.kind == "datetime":
                    day = date.fromisoformat(raw)
                    if is_start:
                        stmt = stmt.where(attr >= datetime.combine(day, time.min))
                    else:
                        stmt = stmt.where(attr < datetime.combine(day + timedelta(days=1), time.min))
                else:
                    value = parse(field, raw)
                    stmt = stmt.where(attr >= value if is_start else attr <= value)
            except ValueError:
                pass
        return stmt


class RadioFilter(ChoiceFilter):
    """Exactly one of the choices."""

    template = "radio"


class DateRangeFilter(RangeFilter):
    """Date or datetime range with quick presets."""

    template = "daterange"
    presets = (("today", "Today", 0), ("7d", "Last 7 days", 6), ("30d", "Last 30 days", 29), ("365d", "Last year", 364))

    @property
    def keys(self) -> list[str]:
        return [f"f_{self.name}_from", f"f_{self.name}_to", f"f_{self.name}_preset"]

    def apply(self, view: Any, stmt: Select, params: Any) -> Select:
        days = {key: days for key, _, days in self.presets}.get(params.get(self.keys[2], ""))
        if days is not None:
            start = date.today() - timedelta(days=days)
            params = {self.keys[0]: start.isoformat(), self.keys[1]: date.today().isoformat()}
        field = view.fields[self.name]
        attr = getattr(view.model, self.name)
        for key, is_start in zip(self.keys, (True, False), strict=False):
            raw = params.get(key, "")
            try:
                day = date.fromisoformat(raw) if raw else None
            except ValueError:
                day = None
            if day is None:
                continue
            if field.kind == "datetime":
                if is_start:
                    stmt = stmt.where(attr >= datetime.combine(day, time.min))
                else:
                    stmt = stmt.where(attr < datetime.combine(day + timedelta(days=1), time.min))
            else:
                stmt = stmt.where(attr >= day if is_start else attr <= day)
        return stmt


class EmptyFilter(Filter):
    """Records where a column or relation is empty or filled in."""

    template = "radio"
    choices = [("empty", "Empty"), ("filled", "Filled")]

    @property
    def keys(self) -> list[str]:
        return [f"f_{self.name}__empty"]

    def get_choices(self, view: Any, session: Any, request: Any) -> list[tuple[str, str]]:
        return [(key, view.t(text)) for key, text in self.choices]

    def apply(self, view: Any, stmt: Select, params: Any) -> Select:
        value = params.get(self.keys[0], "")
        if value not in ("empty", "filled"):
            return stmt
        attr = getattr(view.model, self.name)
        field = view.fields[self.name]
        if field.kind == "relation":
            exists = attr.any() if field.multiple else attr.has()
            return stmt.where(exists if value == "filled" else ~exists)
        empty = attr.is_(None)
        if field.kind in ("string", "text", "richtext"):
            empty = or_(empty, attr == "")
        return stmt.where(empty if value == "empty" else ~empty)


class RelationFilter(Filter):
    """Multi-select with server-side search; works with composite keys."""

    template = "relation"

    def apply_values(self, view: Any, stmt: Select, values: list[str]) -> Select:
        field = view.fields[self.name]
        attr = getattr(view.model, self.name)
        mapper = attr.property.mapper
        clauses = []
        for value in values:
            raw = view.admin.split_id(len(mapper.primary_key), value)
            if raw is None:
                continue
            try:
                parts = []
                for column, item in zip(mapper.primary_key, raw, strict=False):
                    key = mapper.get_property_by_column(column).key
                    spec = column_field(key, column)
                    parts.append(
                        getattr(mapper.class_, key) == (item if spec.kind in ("string", "text") else parse(spec, item))
                    )
                clauses.append(and_(*parts))
            except ValueError:
                pass
        if not clauses:
            return stmt
        clause = or_(*clauses)
        return stmt.where(attr.any(clause) if field.multiple else attr.has(clause))


BY_KIND = {
    "enum": ChoiceFilter,
    "boolean": BooleanFilter,
    "relation": RelationFilter,
    "integer": RangeFilter,
    "number": RangeFilter,
    "decimal": RangeFilter,
    "date": DateRangeFilter,
    "datetime": DateRangeFilter,
    "time": RangeFilter,
    "choice": ChoiceFilter,
}


def make_filter(view: Any, item: Any) -> Filter:
    result = item if isinstance(item, Filter) else BY_KIND.get(view.fields[item].kind, TextFilter)(item)
    field = view.fields.get(result.name)
    if not result.label:
        result.label = field.label if field else result.name.replace("_", " ").capitalize()
    if field and isinstance(result, RangeFilter):
        result.input_type = {"date": "date", "datetime": "date", "time": "time"}.get(field.kind, "number")
    return result
