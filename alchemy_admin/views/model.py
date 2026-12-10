"""ModelView: configuration, permissions, hooks and actions."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,assignment,call-arg,index,misc,operator,type-var,union-attr,var-annotated"

import json
import re
from typing import Any, Generic, get_args, get_origin

from sqlalchemy import Select, String, cast, inspect, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import QueryableAttribute

from ..db import Database
from ..fields import Field, column_field, parse, relation_field
from ..filters import make_filter
from ..forms import FormMixin
from .common import LABEL_ATTRS, OPTIONS_LIMIT, SECRET, ModelT, default_label, escape_like, pluralize
from .config import ConfigMixin
from .listing import ListMixin


class ModelView(ConfigMixin, ListMixin, FormMixin, Generic[ModelT]):
    """Admin section for one model: ``class UserView(ModelView[User])``.

    Everywhere a field is expected you can pass ``User.email`` or ``"email"``.
    Unknown names fail at startup.
    """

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

        if mapper.polymorphic_on is not None and mapper.polymorphic_on in mapper.columns.values():
            # SQLAlchemy sets the discriminator of inherited models itself.
            kind = self.fields[mapper.get_property_by_column(mapper.polymorphic_on).key]
            kind.readonly, kind.required = True, False

        self.auto_pk = {
            n
            for n, c in zip(self.pk_names, self.pk_columns, strict=False)
            # with joined inheritance the key lives in the parent table, so ask the column's own table
            if c is getattr(c.table, "autoincrement_column", None)
            or c.default is not None
            or c.server_default is not None
        }
        visible = [
            n
            for n, f in self.fields.items()
            if n not in hidden and n not in self.exclude and (not SECRET.search(n) or n in self.password_fields)
        ]
        if self.list_display is None:
            long = ("text", "json", "unsupported", "password", "richtext", "array")
            self.list_display = [n for n in visible if self.fields[n].kind not in long and not self.fields[n].multiple][
                :7
            ]
        self._build_layout(visible)
        if self.search_fields is None:
            self.search_fields = [n for n in visible if self.fields[n].kind in ("string", "text", "richtext")]
        for name in self.list_editable:
            field = self.fields.get(name)
            if (
                name not in self.list_display
                or name not in self.form_fields
                or field.multiple
                or field.kind in ("file", "password", "richtext")
            ):
                raise ValueError(f"list_editable: {name} must be a simple field in both list and form")
        self.filters = [make_filter(self, item) for item in self.list_filter]

        self.inlines = [cls() for cls in type(self).inlines]
        for inline in self.inlines:
            inline.attach(self)

    # ---- configuration ----------------------------------------------------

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
                "label": "Edit selected",
                "danger": False,
                "permission": "edit",
                "icon": "edit",
                "confirm": None,
                "location": ("bulk",),
                "form": [],
            }
        found["delete_selected"] = {
            "label": "Delete selected",
            "danger": True,
            "permission": "delete",
            "icon": "delete",
            "confirm": "Delete the selected records?",
            "location": ("bulk",),
            "form": [],
        }
        return {
            k: v
            for k, v in found.items()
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
            for name, value in zip(self.pk_names, raw, strict=False):
                field = self.fields[name]
                parsed = value if field.kind in ("string", "text") else parse(field, value)
                where.append(getattr(self.model, name) == parsed)
        except (ValueError, TypeError):
            return None
        stmt = self.load_forbidden(self.get_query(request).where(*where))
        return session.scalars(stmt).unique().first()

    # ---- list -------------------------------------------------------------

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
