"""Turning mapped attributes into admin fields: introspection, parsing, formatting."""

import json
import uuid
from dataclasses import dataclass
from dataclasses import field as dc_field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Column, Computed
from sqlalchemy import types as sat
from sqlalchemy.orm import RelationshipDirection, RelationshipProperty

from .sanitize import sanitize_html


class Widget:
    """Custom form control for a column. Override ``parse`` and ``format``."""

    input_type = "text"
    template: str | None = None  # Jinja template from ``templates_dir``; gets ``w``

    def parse(self, raw: str) -> Any:
        return raw or None

    def format(self, value: Any) -> str:
        return "" if value is None else str(value)


_TYPE_WIDGETS: dict[type, "Widget"] = {}


def register_type(column_type: type, widget: Widget) -> None:
    """Use ``widget`` for every column of the given SQLAlchemy type."""
    _TYPE_WIDGETS[column_type] = widget


def widget_for(column_type: Any) -> Widget | None:
    return next((w for cls, w in _TYPE_WIDGETS.items() if isinstance(column_type, cls)), None)


@dataclass
class Field:
    name: str
    label: str
    kind: str
    required: bool = False
    nullable: bool = True
    readonly: bool = False
    has_default: bool = False
    max_length: int | None = None
    choices: list[tuple[str, str]] = dc_field(default_factory=list)
    column_type: Any = None
    target: type | None = None
    multiple: bool = False
    widget: Any = None
    help_text: str = ""
    condition: tuple[str, tuple[str, ...]] | None = None
    item: "Field | None" = None  # element type of arrays
    style: str = ""  # widget variant: radio, checkboxes, email, slider...
    placeholder: str = ""
    prefix: str = ""
    suffix: str = ""
    slug_from: str = ""
    default: Any = None
    validators: list = dc_field(default_factory=list)
    min: float | None = None
    max: float | None = None
    step: float | None = None


def humanize(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def column_kind(column_type: Any) -> str:
    t = column_type
    if isinstance(t, sat.Interval):
        return "interval"
    if isinstance(t, sat.TypeDecorator):
        # A decorator may store one type and hand out another (a UUID kept as bytes), so ask it first.
        try:
            if t.python_type is uuid.UUID:
                return "uuid"
        except NotImplementedError:
            pass
        t = t.impl_instance
    # Order matters: Enum subclasses String, Text subclasses String.
    for cls, kind in (
        (sat.Enum, "enum"),
        (sat.Boolean, "boolean"),
        (sat.Integer, "integer"),
        (sat.Float, "number"),
        (sat.Numeric, "decimal"),
        (sat.DateTime, "datetime"),
        (sat.Date, "date"),
        (sat.Time, "time"),
        (sat.Text, "text"),
        (sat.Uuid, "uuid"),
        (sat.JSON, "json"),
        (sat.String, "string"),
        (sat.ARRAY, "array"),
        (sat.Interval, "interval"),
    ):
        if isinstance(t, cls):
            return kind
    return "unsupported"


def column_field(name: str, column: Any) -> Field:
    widget = widget_for(column.type)
    kind = "custom" if widget else column_kind(column.type)
    # ``column_property`` expressions are not table columns: they have no default and cannot be written.
    default = getattr(column, "default", None)
    server_default = getattr(column, "server_default", None)
    generated = not isinstance(column, Column) or isinstance(server_default, Computed)
    has_default = default is not None or server_default is not None
    f = Field(
        name=name,
        label=humanize(name),
        kind=kind,
        nullable=bool(getattr(column, "nullable", True)),
        has_default=has_default,
        column_type=column.type,
        widget=widget,
        help_text=getattr(column, "doc", None) or "",
        readonly=kind == "unsupported",
        max_length=getattr(column.type, "length", None) if kind == "string" else None,
    )
    f.required = not f.nullable and not has_default and kind != "boolean"
    if generated:
        f.readonly, f.required = True, False
    if kind == "enum":
        enum_cls = column.type.enum_class
        if enum_cls:
            f.choices = [(k, str(m.value)) for k, m in enum_cls.__members__.items()]
        else:
            f.choices = [(v, v) for v in column.type.enums]
    elif kind == "array":
        item_kind = column_kind(column.type.item_type)
        f.item = Field(name=name, label=f.label, kind=item_kind, column_type=column.type.item_type, nullable=False)
        f.readonly = item_kind in ("unsupported", "array", "json", "enum")
    return f


def relation_field(rel: RelationshipProperty) -> Field:
    direction = rel.direction
    f = Field(
        name=rel.key,
        label=humanize(rel.key),
        kind="relation",
        target=rel.mapper.class_,
        multiple=bool(rel.uselist),
        readonly=rel.viewonly or direction is RelationshipDirection.ONETOMANY,
    )
    if direction is RelationshipDirection.MANYTOONE:
        f.required = all(not c.nullable for c in rel.local_columns)
    return f


def _is_aware(column_type: Any) -> bool:
    """Whether the column keeps a timezone, also when wrapped in a ``TypeDecorator``."""
    inner = getattr(column_type, "impl_instance", None)
    return bool(getattr(column_type, "timezone", False) or getattr(inner, "timezone", False))


def parse(f: Field, raw: str) -> Any:
    """Convert a submitted string to the Python value. Raises ValueError."""
    if f.kind == "custom":
        return f.widget.parse(raw)
    if f.kind == "password":
        return raw or None
    if f.kind == "tags":
        tags = [line.strip() for line in raw.splitlines() if line.strip()]
        return tags if f.style == "tags" else ", ".join(tags)
    if f.kind == "choice":
        if raw == "":
            return None
        if raw not in {k for k, _ in f.choices}:
            raise ValueError("unknown choice")
        python_type = getattr(f.column_type, "python_type", str)
        return python_type(raw)
    if f.kind == "richtext":
        cleaned = sanitize_html(raw)
        return None if not cleaned and f.nullable else cleaned
    if f.kind in ("string", "text"):
        raw = raw.replace("\r\n", "\n")
        return None if raw == "" and f.nullable else raw
    raw = raw.strip()
    if f.kind == "boolean":
        if raw == "" and f.nullable:
            return None
        return raw.lower() in ("1", "true", "on", "yes")
    if raw == "":
        return None
    if f.kind == "array":
        assert f.item is not None
        return [parse(f.item, line.strip()) for line in raw.splitlines() if line.strip()]
    if f.kind == "interval":
        days, _, clock = raw.rpartition(" ")
        parts = [float(x) for x in clock.split(":")]
        if len(parts) > 3:
            raise ValueError("use D HH:MM:SS")
        hours, minutes, seconds = [0.0] * (3 - len(parts)) + parts
        return timedelta(days=int(days or 0), hours=hours, minutes=minutes, seconds=seconds)
    if f.kind == "integer":
        return int(raw)
    if f.kind == "number":
        return float(raw)
    if f.kind == "decimal":
        try:
            return Decimal(raw)
        except InvalidOperation:
            raise ValueError("not a number") from None
    if f.kind == "date":
        return date.fromisoformat(raw)
    if f.kind == "time":
        return time.fromisoformat(raw)
    if f.kind == "datetime":
        value = datetime.fromisoformat(raw)
        # Timezone-aware columns are shown and entered in UTC.
        if _is_aware(f.column_type) and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value
    if f.kind == "uuid":
        parsed = uuid.UUID(raw)
        return parsed if getattr(f.column_type, "as_uuid", True) else str(parsed)
    if f.kind == "json":
        return json.loads(raw)
    if f.kind == "enum":
        if raw not in {k for k, _ in f.choices}:
            raise ValueError("unknown choice")
        enum_cls = f.column_type.enum_class
        return enum_cls[raw] if enum_cls else raw
    raise ValueError("unsupported type")


def to_input(f: Field, value: Any) -> str:
    """Format a Python value for an HTML input."""
    if f.kind == "custom":
        return f.widget.format(value)
    if f.kind == "password":
        return ""
    if value is None:
        return ""
    if f.kind == "tags":
        items = value if f.style == "tags" else [v.strip() for v in str(value).split(",") if v.strip()]
        return "\n".join(str(v) for v in items)
    if f.kind == "choice":
        return str(getattr(value, "value", value))
    if value is None:
        return ""
    if f.kind == "boolean":
        return "1" if value else "0"
    if f.kind == "array":
        item = f.item
        assert item is not None
        return "\n".join(to_input(item, v) for v in value)
    if f.kind == "interval":
        minutes, seconds = divmod(value.seconds, 60)
        clock = f"{minutes // 60:02d}:{minutes % 60:02d}:{seconds:02d}"
        return f"{value.days} {clock}" if value.days else clock
    if f.kind == "datetime":
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(timespec="seconds")
    if f.kind == "time":
        return value.isoformat(timespec="seconds")
    if f.kind == "json":
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    if f.kind == "enum":
        return getattr(value, "name", None) or str(value)
    return str(value)
