"""Turning the declared attributes into fields, layout and filters."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,assignment,call-arg,index,misc,operator,type-var,union-attr,var-annotated"

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm.attributes import QueryableAttribute

from ..config import (
    FormField,
    ListColumn,
    Section,
    Tab,
    name_of,
    order_key,
    unknown_name,
)
from ..fields import Field, Widget
from ..filters import Filter
from .options import ViewOptions


class ConfigMixin(ViewOptions):
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

    def ref(self, item: Any, where: str, *, extra: tuple[str, ...] = ()) -> str:
        """Turn a field reference into a name and check that it exists."""
        if isinstance(item, QueryableAttribute) and not issubclass(self.model, item.class_):
            raise ValueError(f"{type(self).__name__}.{where}: {item} belongs to another model")
        name = name_of(item)
        head, _, tail = name.partition(".")
        known = [*self.fields, *extra]
        if tail:
            rel = self.mapper.relationships.get(head)
            if rel is None:
                raise unknown_name(f"{type(self).__name__}.{where}", head, list(self.mapper.relationships.keys()))
            if not hasattr(rel.mapper.class_, tail):
                raise unknown_name(f"{type(self).__name__}.{where}", tail, list(rel.mapper.attrs.keys()))
        elif name not in known and not hasattr(self.model, name) and not hasattr(type(self), name):
            raise unknown_name(f"{type(self).__name__}.{where}", name, known)
        return name

    def _normalize(self) -> None:
        """Replace attribute references with names and unpack ListColumn / FormField."""
        self.columns: dict[str, ListColumn] = {}
        computed = tuple(name_of(k) for k in self.formatters)
        if self.list_display is not None:
            names = []
            for item in self.list_display:
                column = item if isinstance(item, ListColumn) else None
                name = self.ref(column.field if column else item, "list_display", extra=computed)
                if column:
                    if column.subtitle is not None:
                        column = replace(column, subtitle=self.ref(column.subtitle, "list_display"))
                    self.columns[name] = column
                names.append(name)
            self.list_display = names
        for attr in (
            "bulk_edit_fields",
            "search_fields",
            "list_editable",
            "list_details",
            "form_fields",
            "exclude",
            "readonly_fields",
            "richtext_fields",
        ):
            value = getattr(self, attr)
            if value is not None:
                setattr(self, attr, [self.ref(item, attr) for item in value])
        for attr in (
            "file_fields",
            "password_fields",
            "widgets",
            "help_texts",
            "validators",
            "badges",
            "formatters",
            "labels",
            "conditional_fields",
        ):
            extra = computed if attr in ("formatters", "labels", "badges") else ()
            setattr(self, attr, {self.ref(k, attr, extra=extra): v for k, v in getattr(self, attr).items()})
        self.badges = {
            name: {str(getattr(k, "value", k)): color for k, color in colors.items()}
            for name, colors in self.badges.items()
        }
        self.list_filter = [
            item if isinstance(item, Filter) else self.ref(item, "list_filter") for item in self.list_filter
        ]
        for item in self.list_filter:
            if isinstance(item, Filter) and not isinstance(item.name, str):
                item.name = self.ref(item.name, "list_filter")
        self.ordering = [order_key(item, self.mapper) for item in self.ordering]
        for item in self.ordering:
            self.ref(item.lstrip("-"), "ordering")
        if self.ordering_field is not None:
            self._check_owner("ordering_field", self.model)
            self.ordering_field = self.ref(self.ordering_field, "ordering_field")

    def _check_owner(self, attr: str, model: type) -> None:
        owner = getattr(self, f"{attr}_owner", None)
        if owner is not None and not issubclass(model, owner):
            raise ValueError(f"{type(self).__name__}.{attr} belongs to another model: {owner.__name__}")

    def _customize_fields(self) -> None:
        for key, label in self.labels.items():
            if key in self.fields:
                self.fields[key].label = label
        for key in self.file_fields:
            self.fields[key].kind = "file"
        for key in self.password_fields:
            self.fields[key].kind = "password"
            self.fields[key].max_length = None  # the column limit applies to the hash
        for key in self.richtext_fields:
            self.fields[key].kind = "richtext"
        for key, widget in self.widgets.items():
            self._set_widget(self.fields[key], widget)
        for key, text in self.help_texts.items():
            self.fields[key].help_text = text
        for key, checks in self.validators.items():
            self.fields[key].validators = list(checks)
        for key, condition in self.conditional_fields.items():
            self._set_condition(self.fields[key], condition, "conditional_fields")
        for item in self.fields_config:
            self._configure(item)

    def _set_widget(self, field: Field, widget: Any) -> None:
        if isinstance(widget, Widget):
            field.kind, field.widget, field.readonly = "custom", widget, False
        elif widget == "richtext":
            field.kind = "richtext"
        elif widget == "textarea":
            field.kind = "text"
        elif widget == "tags":
            if field.kind not in ("json", "array", "string", "text"):
                raise ValueError(f"tags widget needs a JSON, ARRAY or text column: {field.name}")
            field.style = "tags" if field.kind in ("json", "array") else "tags-text"
            field.kind = "tags"
        elif widget == "checkboxes" and not field.multiple:
            raise ValueError(f"checkboxes widget needs a many-to-many relation: {field.name}")
        else:
            field.style = widget

    def _set_condition(self, field: Field, condition: tuple, where: str) -> None:
        other, expected = condition
        values = expected if isinstance(expected, (list, tuple, set)) else (expected,)
        field.condition = (
            self.ref(other, where),
            tuple("1" if v is True else "0" if v is False else str(getattr(v, "name", v)) for v in values),
        )

    def _configure(self, item: FormField) -> None:
        name = self.ref(item.field, "fields_config")
        field = self.fields[name]
        if item.widget is not None:
            self._set_widget(field, item.widget)
        for attr in ("label", "help_text", "placeholder", "prefix", "suffix"):
            if value := getattr(item, attr):
                setattr(field, attr, value)
        field.readonly = field.readonly or item.readonly
        if item.required is not None:
            field.required = item.required
        if item.choices is not None:
            field.choices = [(str(getattr(k, "name", k)), label) for k, label in item.choices]
            if field.kind != "enum":
                field.kind = "choice"
        if item.validators:
            field.validators = [*field.validators, *item.validators]
        if item.show_if:
            self._set_condition(field, item.show_if, "fields_config")
        if item.slug_from is not None:
            field.slug_from = self.ref(item.slug_from, "fields_config")
        field.default, field.min, field.max, field.step = item.default, item.min, item.max, item.step

    def _build_layout(self, visible: list[str]) -> None:
        """Normalize ``layout``/``fieldsets`` to ``tabs = [(title, [(Section, rows)])]``."""
        source: Sequence[Any] = self.layout or [Tab(title, list(names)) for title, names in self.fieldsets]
        editable = [
            n for n in visible if n not in self.auto_pk and not (self.fields[n].multiple and self.fields[n].readonly)
        ]
        if not source:
            if self.form_fields is None:
                self.form_fields = editable
            source = [Section(fields=list(self.form_fields))]

        def rows(items: Sequence[Any]) -> list[list[str]]:
            return [[self.ref(i, "layout") for i in (row if isinstance(row, tuple) else (row,))] for row in items]

        def sections(items: Sequence[Any]) -> list:
            result, loose = [], []
            for item in items:
                if isinstance(item, Section):
                    if loose:
                        result.append((Section(), rows(loose)))
                        loose = []
                    result.append((item, rows(item.fields)))
                else:
                    loose.append(item)
            if loose:
                result.append((Section(), rows(loose)))
            return result

        if any(isinstance(i, Tab) for i in source):
            if not all(isinstance(i, Tab) for i in source):
                raise ValueError(f"{type(self).__name__}.layout: either all top-level items are tabs or none")
            self.tabs = [(tab.title, sections(tab.sections)) for tab in source]
        else:
            self.tabs = [("", sections(source))]
        names = [n for _, parts in self.tabs for _, lines in parts for line in lines for n in line]
        if self.layout or self.fieldsets:
            self.form_fields = names
