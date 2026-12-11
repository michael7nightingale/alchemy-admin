"""Constants and small helpers shared by the view modules."""

import enum
import re
from typing import Any, TypeVar

from sqlalchemy import inspect

OPTIONS_LIMIT = 20


LABEL_ATTRS = ("name", "title", "label", "email", "username")


SECRET = re.compile("password|secret|token|hash", re.I)


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def default_label(obj: Any) -> str:
    if hasattr(obj, "__admin_label__"):
        return str(obj.__admin_label__())
    # SQLModel/Pydantic define __str__ as a field dump, which is no label.
    if type(obj).__str__ is not object.__str__ and not hasattr(type(obj), "model_fields"):
        return str(obj)
    for attr in LABEL_ATTRS:
        value = getattr(obj, attr, None)
        if value:
            return str(value)
    identity = inspect(obj).identity or ()
    return f"{type(obj).__name__} #{', '.join(map(str, identity))}"


ModelT = TypeVar("ModelT")


def key_text(value: Any) -> str:
    """A primary key value as it appears in URLs; enum keys use the member name."""
    return value.name if isinstance(value, enum.Enum) else str(value)


def pluralize(name: str) -> str:
    """English plural for default titles; set ``name_plural`` for other languages."""
    if re.search(r"[^aiousy\W]s$", name):  # already plural: Settings, Defaults, Contents
        return name
    if re.search(r"(s|x|z|ch|sh)$", name, re.I):
        return name + "es"
    if re.search(r"[^aeiou]y$", name, re.I):
        return name[:-1] + "ies"
    return name + "s"
