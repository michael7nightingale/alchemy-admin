"""Every option a ``ModelView`` or ``Inline`` can declare. See the docs for what each one does."""

from collections.abc import Callable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from sqlalchemy import Select

from ..config import Color, FieldRef, FormField, LayoutRow, ListColumn, Section, Tab, Validator
from ..fields import Widget
from ..filters import Filter
from ..storage import Storage

if TYPE_CHECKING:
    from .inline import Inline


class ViewOptions:
    model: type[Any]
    name: str = ""
    name_plural: str = ""
    slug: str = ""
    category: str = ""
    icon: str = "table"
    show_in_menu: bool = True
    bind: Any = None  # engine or session factory, if the model lives in another database

    # list
    list_display: Sequence[FieldRef | ListColumn] | None = None
    search_fields: Sequence[FieldRef] | None = None  # also related(Model.rel, Other.column)
    list_filter: Sequence[FieldRef | Filter] = ()
    list_tabs: Sequence[tuple[str, Callable[[Select], Select] | None]] = ()
    list_editable: Sequence[FieldRef] = ()
    list_details: Sequence[FieldRef] = ()  # columns shown when a row is expanded
    ordering: Sequence[Any] = ()  # "-created_at" or Model.created_at.desc()
    ordering_field: FieldRef | None = None  # integer column: rows can be dragged
    per_page: int = 25
    show_total: bool = True  # False skips COUNT(*) on huge tables
    count_on_dashboard: bool = True
    search_in_palette: bool = True
    bulk_edit_fields: Sequence[FieldRef] = ()  # editable for all selected records at once

    # form
    form_fields: Sequence[FieldRef] | None = None
    layout: Sequence[Tab | Section | LayoutRow] = ()
    fieldsets: Sequence[tuple[str, Sequence[FieldRef]]] = ()  # shorthand for tabs
    fields_config: Sequence[FormField] = ()
    exclude: Sequence[FieldRef] = ()
    readonly_fields: Sequence[FieldRef] = ()
    inlines: Sequence[type["Inline[Any]"]] = ()
    file_fields: Mapping[Any, Storage] = MappingProxyType({})
    password_fields: Mapping[Any, Callable[[str], str]] = MappingProxyType({})
    richtext_fields: Sequence[FieldRef] = ()
    widgets: Mapping[Any, Widget] = MappingProxyType({})
    help_texts: Mapping[Any, str] = MappingProxyType({})
    conditional_fields: Mapping[Any, tuple[Any, Any]] = MappingProxyType({})
    validators: Mapping[Any, Sequence[Validator]] = MappingProxyType({})

    labels: Mapping[Any, str] = MappingProxyType({})
    formatters: Mapping[Any, Callable[[Any], Any]] = MappingProxyType({})
    badges: Mapping[Any, Mapping[Any, Color]] = MappingProxyType({})  # field -> {value: color}
    can_view: bool = True
    can_create: bool = True
    can_edit: bool = True
    can_delete: bool = True
    can_export: bool = True
    can_import: bool = False
    export_limit: int = 10_000
    import_limit: int = 5_000

    list_template: str = "list.html"
    form_template: str = "form.html"
