"""ModelView and Inline: per-model configuration, list queries and cells.

Every method taking a ``session`` runs inside ``Database.run`` and receives a
sync Session, for async applications too.
"""

# The public attributes accept mapped attributes, strings and config objects; ``_normalize`` turns
# them into plain names in place, which mypy cannot follow inside this module.
# mypy: disable-error-code="arg-type,assignment,call-arg,index,misc,operator,type-var,union-attr,var-annotated"

import json
import re
from dataclasses import replace
from types import MappingProxyType
from typing import Any, Callable, Generic, Mapping, Sequence, TypeVar, get_args, get_origin

from sqlalchemy import Select, String, and_, cast, func, inspect, or_, select
from sqlalchemy.orm import Session, object_session, selectinload, with_parent
from sqlalchemy.orm.attributes import QueryableAttribute

from .config import (
    Color, FieldRef, FormField, LayoutRow, ListColumn, Section, Tab, Validator, name_of, order_key, unknown_name,
)
from .db import Database
from .fields import Field, Widget, column_field, humanize, parse, relation_field, to_input
from .filters import Filter, make_filter
from .forms import FormMixin, ValidationError, fingerprint
from .sanitize import strip_tags
from .storage import IMAGES, Storage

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


def pluralize(name: str) -> str:
    """English plural for default titles; set ``name_plural`` for other languages."""
    if re.search(r"(s|x|z|ch|sh)$", name, re.I):
        return name + "es"
    if re.search(r"[^aeiou]y$", name, re.I):
        return name[:-1] + "ies"
    return name + "s"


class ModelView(FormMixin, Generic[ModelT]):
    """Admin section for one model: ``class UserView(ModelView[User])``.

    Everywhere a field is expected you can pass ``User.email`` or ``"email"``.
    Unknown names fail at startup.
    """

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

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        for base in cls.__dict__.get("__orig_bases__", ()):
            origin, args = get_origin(base), get_args(base)
            if isinstance(origin, type) and issubclass(origin, ModelView) and args and isinstance(args[0], type):
                cls.model = args[0]
        # A mapped attribute is a descriptor and would hijack self.<name>: keep its key instead.
        for attr in ("relation", "ordering_field"):
            value = cls.__dict__.get(attr)
            if isinstance(value, QueryableAttribute):
                setattr(cls, f"{attr}_owner", value.class_)
                setattr(cls, attr, value.key)

    def __init__(self, model: type[ModelT] | None = None):
        if model is not None:
            self.model = model
        self.admin: Any = None  # set on registration
        self.database = Database(self.bind) if self.bind is not None else None
        mapper = self.mapper = inspect(self.model)
        cls_name = self.model.__name__
        self.name = self.name or re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", cls_name)
        self.name_plural = self.name_plural or pluralize(self.name)
        self.slug = self.slug or re.sub(r"\W+", "-", self.name_plural.lower())
        self.pk_columns = list(mapper.primary_key)
        self.pk_names = [mapper.get_property_by_column(c).key for c in self.pk_columns]

        fk_columns: set = set()
        for rel in mapper.relationships:
            if rel.direction.name == "MANYTOONE" and not rel.viewonly:
                fk_columns.update(rel.local_columns)

        self.fields: dict[str, Field] = {}
        hidden: set[str] = set()
        for attr in mapper.column_attrs:
            column = attr.columns[0]
            self.fields[attr.key] = column_field(attr.key, column)
            if column in fk_columns:
                hidden.add(attr.key)
        for rel in mapper.relationships:
            if rel.lazy not in ("dynamic", "write_only"):
                self.fields[rel.key] = relation_field(rel)

        self._normalize()
        self._customize_fields()

        table = mapper.local_table
        autoincrement = getattr(table, "autoincrement_column", None)
        self.auto_pk = {
            n for n, c in zip(self.pk_names, self.pk_columns)
            if c is autoincrement or c.default is not None or c.server_default is not None
        }
        visible = [
            n for n, f in self.fields.items()
            if n not in hidden and n not in self.exclude and (not SECRET.search(n) or n in self.password_fields)
        ]
        if self.list_display is None:
            long = ("text", "json", "unsupported", "password", "richtext", "array")
            self.list_display = [
                n for n in visible if self.fields[n].kind not in long and not self.fields[n].multiple
            ][:7]
        self._build_layout(visible)
        if self.search_fields is None:
            self.search_fields = [n for n in visible if self.fields[n].kind in ("string", "text", "richtext")]
        for name in self.list_editable:
            field = self.fields.get(name)
            if (name not in self.list_display or name not in self.form_fields
                    or field.multiple or field.kind in ("file", "password", "richtext")):
                raise ValueError(f"list_editable: {name} must be a simple field in both list and form")
        self.filters = [make_filter(self, item) for item in self.list_filter]

        self.inlines = [cls() for cls in type(self).inlines]
        for inline in self.inlines:
            inline.attach(self)

    # ---- configuration ----------------------------------------------------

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
        for attr in ("bulk_edit_fields", "search_fields", "list_editable", "list_details", "form_fields", "exclude",
                     "readonly_fields", "richtext_fields"):
            value = getattr(self, attr)
            if value is not None:
                setattr(self, attr, [self.ref(item, attr) for item in value])
        for attr in ("file_fields", "password_fields", "widgets", "help_texts", "validators", "badges",
                     "formatters", "labels", "conditional_fields"):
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
        field.condition = (self.ref(other, where), tuple(
            "1" if v is True else "0" if v is False else str(getattr(v, "name", v)) for v in values
        ))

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
            n for n in visible
            if n not in self.auto_pk and not (self.fields[n].multiple and self.fields[n].readonly)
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

    def t(self, text: str, **values: Any) -> str:
        return self.admin.t(text, **values)

    @property
    def db(self) -> Database:
        return self.database or self.admin.db

    # ---- permissions and hooks (override) ---------------------------------

    def nav_badge(self, session: Session, request: Any) -> str | int | None:
        """A small counter next to the menu item."""
        return None

    @property
    def restricted(self) -> bool:
        """Whether ``get_query`` was overridden, so related records must be checked."""
        return type(self).get_query is not ModelView.get_query

    def has_permission(self, request: Any, permission: str) -> bool:
        return getattr(self, f"can_{permission}", False)

    def get_query(self, request: Any) -> Select[Any]:
        """Base query. Restrict it for row-level access; it applies everywhere."""
        return select(self.model)

    def before_save(self, session: Session, obj: ModelT, data: dict, created: bool, request: Any) -> None:
        pass

    def after_save(self, session: Session, obj: ModelT, created: bool, request: Any) -> None:
        pass

    def before_delete(self, session: Session, obj: ModelT, request: Any) -> None:
        pass

    async def after_commit(self, request: Any, event: str, object_ids: list[str]) -> None:
        """Runs after a successful transaction: send emails, publish events, drop caches.

        ``event`` is ``create``, ``update``, ``delete``, ``import`` or an action name.
        """

    def label(self, obj: ModelT) -> str:
        return default_label(obj)

    # ---- actions ----------------------------------------------------------

    def actions(self, request: Any, location: str = "bulk") -> dict[str, dict]:
        found: dict[str, dict] = {}
        for cls in reversed(type(self).__mro__):
            for key, value in vars(cls).items():
                if meta := getattr(value, "_action", None):
                    found[key] = meta
        if self.bulk_edit_fields:
            found["edit_selected"] = {
                "label": "Edit selected", "danger": False, "permission": "edit", "icon": "edit",
                "confirm": None, "location": ("bulk",), "form": [],
            }
        found["delete_selected"] = {
            "label": "Delete selected", "danger": True, "permission": "delete", "icon": "delete",
            "confirm": "Delete the selected records?", "location": ("bulk",), "form": [],
        }
        return {
            k: v for k, v in found.items()
            if location in v["location"] and self.has_permission(request, v["permission"])
        }

    def delete_selected(self, session: Session, objects: list, request: Any) -> str:
        for obj in objects:
            self.before_delete(session, obj, request)
            self.forget_files(request, obj)
            self.admin.record(session, request, self, "delete", self.object_id(obj), self.label(obj))
            session.delete(obj)
        return self.t("Deleted: {n}", n=len(objects))

    def cascade_preview(self, obj: Any, limit: int = 100) -> list[tuple[str, str]]:
        """Records the ORM will delete together with ``obj``, for the confirmation page."""
        found: list[tuple[str, str]] = []
        seen = {id(obj)}
        queue = [obj]
        while queue and len(found) < limit:
            current = queue.pop(0)
            for rel in inspect(type(current)).relationships:
                if not rel.cascade.delete or rel.lazy in ("dynamic", "write_only"):
                    continue
                value = getattr(current, rel.key)
                items = list(value) if rel.uselist else [value]
                for item in items:
                    if item is not None and id(item) not in seen and len(found) < limit:
                        seen.add(id(item))
                        found.append((type(item).__name__, self.admin.label_for(item)))
                        queue.append(item)
        return found

    # ---- identity ---------------------------------------------------------

    def object_id(self, obj: Any) -> str:
        values = [str(getattr(obj, n)) for n in self.pk_names]
        return values[0] if len(values) == 1 else json.dumps(values)

    def get_object(self, session: Session, request: Any, object_id: str) -> Any:
        raw = self.admin.split_id(len(self.pk_names), object_id)
        if raw is None:
            return None
        try:
            where = []
            for name, value in zip(self.pk_names, raw):
                field = self.fields[name]
                parsed = value if field.kind in ("string", "text") else parse(field, value)
                where.append(getattr(self.model, name) == parsed)
        except (ValueError, TypeError):
            return None
        return session.scalars(self.get_query(request).where(*where)).unique().first()

    # ---- list -------------------------------------------------------------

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
            return stmt
        subtitles = [c.subtitle for c in self.columns.values() if c.subtitle]
        names = {n.partition(".")[0] for n in [*self.list_display, *self.list_details, *subtitles]}
        relations = [
            selectinload(getattr(self.model, r.key)) for r in self.mapper.relationships
            if r.key in names and r.lazy in ("select", True)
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
            n for n in self.list_display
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
                cell["text"] = (column.format(value) if callable(column.format)
                                else column.format.format(value))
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

    # ---- relation options -------------------------------------------------

    def related_view(self, target: type) -> "ModelView":
        view = self.admin.view_for(target)
        if view is None:
            view = ModelView(target)
            view.admin = self.admin
        return view

    def options(self, session: Session, request: Any, field: Field, q: str) -> list[dict]:
        view = self.related_view(field.target)
        stmt = view.get_query(request)
        if q:
            mapper = inspect(field.target)
            registered = self.admin.view_for(field.target)
            names = view.search_fields if registered else [n for n in LABEL_ATTRS if n in mapper.column_attrs]
            pattern = f"%{escape_like(q)}%"
            clauses = [view._search_clause(n, pattern) for n in names] or [
                cast(mapper.primary_key[0], String).ilike(pattern, escape="\\")
            ]
            stmt = stmt.where(or_(*clauses))
        return [self.option(o) for o in session.scalars(stmt.limit(OPTIONS_LIMIT)).unique()]

    def option(self, obj: Any) -> dict:
        identity = [str(v) for v in inspect(obj).identity]
        return {
            "id": identity[0] if len(identity) == 1 else json.dumps(identity),
            "label": self.admin.label_for(obj),
        }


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
            r.key for r in self.mapper.relationships
            if r.direction.name == "MANYTOONE" and set(r.local_columns) <= remote
        }
        # The key pointing at the parent is filled by the relationship, with or without a backref.
        table_columns = set(self.mapper.columns)
        back |= {self.mapper.get_property_by_column(c).key for c in remote if c in table_columns}
        self.form_fields = [n for n in self.form_fields if n not in back]
        parent.form_fields = [n for n in parent.form_fields if n != self.relation]
        parent.tabs = [
            (title, [(section, [[n for n in line if n != self.relation] for line in lines])
                     for section, lines in parts])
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

    def collect_rows(self, session: Session, request: Any, parent_obj: Any, form: Any,
                     written: list, prefix: str = "") -> tuple[list, dict]:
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
