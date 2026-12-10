"""Typed building blocks for ``ModelView``: references, columns, form fields, layout, validators."""

import difflib
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Union

from sqlalchemy.orm.attributes import QueryableAttribute
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import UnaryExpression

#: A field of a model: its name, the mapped attribute (``User.email``) or an ``@display`` method.
FieldRef = Union[str, QueryableAttribute, Callable]  # noqa: UP007
Color = Literal["green", "red", "yellow", "blue", "gray", "primary"]
ColumnStyle = Literal["text", "money", "number", "image", "link", "email", "progress", "code", "color"]
WidgetName = Literal[
    "textarea",
    "radio",
    "checkboxes",
    "color",
    "email",
    "url",
    "tel",
    "slider",
    "tags",
    "richtext",
]
Permission = Literal["view", "create", "edit", "delete", "export", "import"]
Validator = Callable[[Any], None]


def name_of(ref: Any) -> str:
    """``User.email``, ``"email"`` or a method to its name."""
    if isinstance(ref, str):
        return ref
    if isinstance(ref, QueryableAttribute):
        return ref.key
    if callable(ref) and hasattr(ref, "__name__"):
        return ref.__name__
    raise TypeError(f"expected a field name or a mapped attribute, got {ref!r}")


def related(relation: QueryableAttribute, column: QueryableAttribute) -> str:
    """A column of a related model: ``related(Product.category, Category.name)``."""
    return f"{relation.key}.{column.key}"


def order_key(ref: Any, mapper: Any) -> str:
    """``Product.created_at.desc()`` to ``"-created_at"``."""
    if isinstance(ref, UnaryExpression):
        key = mapper.get_property_by_column(ref.element).key
        return f"-{key}" if ref.modifier is operators.desc_op else key
    if isinstance(ref, str):
        return ref
    return name_of(ref)


def unknown_name(where: str, name: str, known: Sequence[str]) -> ValueError:
    close = difflib.get_close_matches(name, known, 1)
    hint = f" Did you mean '{close[0]}'?" if close else ""
    return ValueError(f"{where}: unknown field '{name}'.{hint}")


@dataclass
class ListColumn:
    """How one column of the list looks."""

    field: FieldRef
    label: str = ""
    style: ColumnStyle | None = None
    format: str | Callable[[Any], str] | None = None  # "{:,.2f}" or a function of the value
    prefix: str = ""
    suffix: str = ""
    subtitle: FieldRef | None = None  # second, muted line
    badge: dict[Any, Color] | None = None
    align: Literal["left", "center", "right"] | None = None
    sortable: bool = True
    max_value: float = 100  # for style="progress"


@dataclass
class FormField:
    """How one form field looks and behaves."""

    field: FieldRef
    label: str = ""
    help_text: str = ""
    placeholder: str = ""
    widget: WidgetName | Any = None  # a name or a ``Widget`` instance
    prefix: str = ""
    suffix: str = ""
    readonly: bool = False
    required: bool | None = None  # None keeps what the column says
    default: Any = None
    choices: Sequence[tuple[Any, str]] | None = None
    slug_from: FieldRef | None = None  # fill from another field while creating
    validators: Sequence[Validator] = ()
    show_if: tuple[FieldRef, Any] | None = None  # (other field, value or values)
    min: float | None = None
    max: float | None = None
    step: float | None = None


#: One line of a section: a field, or a tuple of fields placed side by side.
LayoutRow = Union[FieldRef, "tuple[FieldRef, ...]"]


@dataclass
class Section:
    title: str = ""
    fields: Sequence[LayoutRow] = ()
    description: str = ""
    collapsible: bool = False
    collapsed: bool = False


@dataclass
class Tab:
    title: str
    sections: Sequence[Section | LayoutRow] = field(default_factory=list)


# ---- validators -------------------------------------------------------------


def min_value(limit: Any) -> Validator:
    def check(value: Any) -> None:
        if value < limit:
            raise ValueError(f">= {limit}")

    return check


def max_value(limit: Any) -> Validator:
    def check(value: Any) -> None:
        if value > limit:
            raise ValueError(f"<= {limit}")

    return check


def min_length(limit: int) -> Validator:
    def check(value: Any) -> None:
        if len(value) < limit:
            raise ValueError(f"length >= {limit}")

    return check


def regex(pattern: str, message: str = "wrong format") -> Validator:
    compiled = re.compile(pattern)

    def check(value: Any) -> None:
        if not compiled.fullmatch(str(value)):
            raise ValueError(message)

    return check


email = regex(r"[^@\s]+@[^@\s]+\.[^@\s]+", "not an e-mail address")
