"""Decorators for custom actions and computed list columns."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar

F = TypeVar("F", bound=Callable[..., Any])


@dataclass
class ActionField:
    """One input of the form shown before an action runs."""

    name: str
    label: str = ""
    kind: str = "text"  # text textarea number date boolean select
    required: bool = True
    choices: list[tuple[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.label = self.label or self.name.replace("_", " ").capitalize()


def action(
    label: str,
    *,
    confirm: str | None = None,
    danger: bool = False,
    permission: str = "edit",
    location: str | tuple[str, ...] = "bulk",
    form: list[ActionField] | None = None,
    icon: str = "",
) -> Callable[[F], F]:
    """Declare an action. ``location`` is any of ``bulk row detail toolbar``.

    ``bulk``/``row``/``detail`` methods are ``(self, session, objects, request)``,
    ``toolbar`` methods are ``(self, session, request)``. With ``form`` they also get
    ``data`` (dict). Return a message, a Starlette Response, or None.
    """

    def wrap(fn: F) -> F:
        locations = (location,) if isinstance(location, str) else tuple(location)
        fn._action = {  # ty: ignore[missing-attribute]
            "label": label,
            "confirm": confirm,
            "danger": danger,
            "permission": permission,
            "location": locations,
            "form": form or [],
            "icon": icon,
        }
        return fn

    return wrap


def display(label: str = "", *, boolean: bool = False, badge: dict[Any, str] | None = None) -> Callable[[F], F]:
    """Use a view method ``(self, obj)`` as a column in ``list_display``."""

    def wrap(fn: F) -> F:
        meta = {"label": label, "boolean": boolean, "badge": badge}
        fn._display = meta  # ty: ignore[missing-attribute]
        return fn

    return wrap
