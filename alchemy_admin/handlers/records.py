"""Create, edit, delete confirmation and history."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import json
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response

from ..forms import ValidationError, fingerprint
from ..storage import IMAGES
from ..views import ModelView

logger = logging.getLogger("alchemy_admin")


class RecordHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

    async def form_view(self, request: Request) -> Response:
        created = request.url.path.rstrip("/").endswith("/new")
        view = await self.view_or_404(request, "create" if created else "view")
        object_id = None if created else request.query_params.get("id", "")
        editable = created or view.has_permission(request, "edit")
        forms = [view, *view.inlines]
        form = None
        errors: dict[str, str] = {}

        if request.method == "POST":
            if not editable:
                raise HTTPException(403, "You do not have permission to edit")
            file_count = sum(len(v.file_fields) for v in forms)
            form = await self.checked_form(request, max_files=200 if file_count else 0)
            written: list = []
            saved = False
            try:
                new_id = await view.db.run(lambda s: view.save(s, request, object_id, form, written))
                saved = True
            except ValidationError as exc:
                errors = exc.errors
            except IntegrityError as exc:
                errors = {"": self.database_error(exc)}
            except SQLAlchemyError as exc:
                errors = {"": self.database_error(exc)}
            finally:
                if not saved:  # do not leave orphaned uploads behind
                    for storage, name in written:
                        storage.delete(name)
            if saved:
                await self.delete_orphans(request)
                await view.after_commit(request, "create" if created else "update", [new_id])
                message = self.t("{name} created." if created else "{name} saved.", name=view.name)
                if form.get("_continue"):
                    return self.redirect(request, f"/{view.slug}/edit?" + urlencode({"id": new_id}), message)
                if form.get("_addanother"):
                    return self.redirect(request, f"/{view.slug}/new", message)
                return self.redirect(request, f"/{view.slug}", message)

        root = f"{self.base(request)}/{view.slug}"

        def widgets(
            target: ModelView,
            values: dict,
            locked: bool,
            new: bool,
            prefix: str,
            inline: str = "",
            row_id: str = "",
            current: dict | None = None,
        ) -> list:
            items = []
            scope = f"{root}/inline/{inline}" if inline else root
            for name in target.form_fields:
                field = target.fields[name]
                key = prefix + name
                file_url = ""
                if field.kind == "file" and values[name] and object_id:
                    query = {"id": object_id, **({"row": row_id} if inline else {})}
                    file_url = f"{scope}/file/{name}?{urlencode(query)}"
                was = ""
                if not new and field.kind not in ("file", "password"):
                    # after a failed save keep the token of the first rendering
                    was = form.get("_was-" + key, "") if form is not None else fingerprint(field, values[name])
                    if key in request.state.conflicts and current is not None:
                        # saving again is a deliberate overwrite of the value shown in the message
                        was = fingerprint(field, current[name])
                items.append(
                    {
                        "was": was,
                        "field": field,
                        "name": key,
                        "value": values[name],
                        "file_url": file_url,
                        "readonly": locked or target.is_readonly(name, new),
                        "error": errors.get(key, ""),
                        "options_url": f"{scope}/options/{name}",
                        "show_if": (prefix + field.condition[0], json.dumps(field.condition[1]))
                        if field.condition
                        else None,
                        "slug_from": prefix + field.slug_from if field.slug_from and new else "",
                    }
                )
            return items

        def load(session: Any) -> tuple:
            obj = None
            if not created:
                obj = view.get_object(session, request, object_id)
                if obj is None:
                    raise HTTPException(404, "Record not found")
            values = view.form_values(obj, request=request)
            current = dict(values)
            if form is not None:
                view.refill(session, request, values, form, created)
            main = widgets(view, values, not editable, created, "", current=current)
            for widget in main:
                if widget["field"].style == "checkboxes":
                    related = view.related_view(widget["field"].target)
                    # ponytail: first 200; use the default search widget for larger tables
                    stmt = related.get_query(request).limit(200)
                    widget["options"] = [view.option(o) for o in session.scalars(stmt).unique()]

            def block(
                inline: ModelView, parent_obj: Any, prefix: str, depth: int, path: str, parent_editable: bool
            ) -> dict:
                url_path = f"{path}.{inline.relation}" if path else inline.relation
                can_edit = parent_editable and inline.has_permission(request, "edit")
                can_add = parent_editable and inline.has_permission(request, "create")
                placeholder = f"__i{depth}__"

                def row(
                    index: str,
                    row_id: str,
                    row_values: dict,
                    locked: bool,
                    new: bool,
                    child: Any = None,
                    delete: bool = False,
                    current: dict | None = None,
                ) -> dict:
                    row_prefix = inline.row_prefix(prefix, index)
                    return {
                        "prefix": row_prefix,
                        "id": row_id,
                        "delete": delete,
                        "widgets": widgets(inline, row_values, locked, new, row_prefix, url_path, row_id, current),
                        "nested": [
                            block(nested, child, row_prefix, depth + 1, url_path, can_add if new else can_edit)
                            for nested in inline.inlines
                            if nested.has_permission(request, "view")
                        ],
                    }

                existing = {inline.object_id(c): c for c in inline.children(session, request, parent_obj)}
                rows = []
                if form is None:
                    for i, (row_id, child) in enumerate(existing.items()):
                        shown = inline.form_values(child, request=request)
                        rows.append(row(str(i), row_id, shown, not can_edit, False, child))
                else:
                    for i in inline.row_indexes(form, prefix):
                        row_prefix = inline.row_prefix(prefix, i)
                        child = existing.get(form[row_prefix + "_id"])
                        new = child is None
                        stored = inline.form_values(child, request=request)
                        filled = inline.refill(session, request, dict(stored), form, new, row_prefix)
                        rows.append(
                            row(
                                i,
                                "" if new else form[row_prefix + "_id"],
                                filled,
                                not (can_add if new else can_edit),
                                new,
                                child,
                                bool(form.get(row_prefix + "_delete")),
                                stored,
                            )
                        )
                indexes = [int(i) for i in inline.row_indexes(form or {}, prefix)]
                return {
                    "name": inline.relation,
                    "title": inline.name_plural,
                    "rows": rows,
                    "stacked": inline.stacked,
                    # the blank row of a block that is itself blank is enough: no recursion without a template
                    "blank": row(placeholder, "", inline.form_values(None), False, True),
                    "placeholder": placeholder,
                    "can_add": can_add,
                    "can_delete": parent_editable and inline.has_permission(request, "delete"),
                    "next": 1 + max(indexes, default=len(rows)),
                }

            inlines = [
                block(inline, obj, "", 1, "", editable)
                for inline in view.inlines
                if inline.has_permission(request, "view")
            ]
            title = self.t("New {name}", name=view.name) if created else view.label(obj)
            return main, inlines, title

        main, inlines, title = await view.db.run(load)
        by_name = {w["name"]: w for w in main}
        tabs = [
            (
                title_,
                [(section, [[by_name[n] for n in line if n in by_name] for line in lines]) for section, lines in parts],
            )
            for title_, parts in view.tabs
        ]
        blocks, every = list(inlines), list(main)
        while blocks:
            blank = blocks.pop()["blank"]
            every += blank["widgets"]
            blocks += blank["nested"]
        return self.render(
            request,
            view.form_template,
            400 if errors else 200,
            view=view,
            widgets=main,
            tabs=tabs,
            inlines=inlines,
            errors=errors,
            title=title,
            object_id=object_id,
            editable=editable,
            created=created,
            multipart=any(v.file_fields for v in forms),
            richtext=any(w["field"].kind == "richtext" for w in every),
            detail_actions={} if created else view.actions(request, "detail"),
            history=not created and self.audit_model is not None,
            can_delete=not created and view.has_permission(request, "delete"),
        )

    async def delete_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "delete")
        object_id = request.query_params.get("id", "")
        if request.method == "GET":

            def load(session: Any) -> tuple:
                obj = view.get_object(session, request, object_id)
                if obj is None:
                    raise HTTPException(404, "Record not found")
                return view.label(obj), view.cascade_preview(obj)

            title, related = await view.db.run(load)
            return self.render(request, "delete.html", view=view, title=title, related=related, object_id=object_id)
        await self.checked_form(request)
        return await self._run_action(request, view, "delete_selected", [object_id], {})

    async def history_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "view")
        object_id = request.query_params.get("id", "")
        if self.audit_model is None:
            raise HTTPException(404, "Page not found")

        def load(session: Any) -> tuple:
            obj = view.get_object(session, request, object_id)
            if obj is None:
                raise HTTPException(404, "Record not found")
            log = self.audit_model
            stmt = select(log).where(log.view == view.slug, log.object_id == object_id)
            entries = [self._entry(e) for e in session.scalars(stmt.order_by(log.id.desc()).limit(200))]
            return view.label(obj), entries

        title, entries = await view.db.run(load)
        return self.render(request, "history.html", view=view, title=title, entries=entries, object_id=object_id)

    def _target(self, request: Request, view: ModelView) -> ModelView:
        for relation in filter(None, request.path_params.get("relation", "").split(".")):
            view = next((i for i in view.inlines if i.relation == relation and i.has_permission(request, "view")), None)
            if view is None:
                raise HTTPException(404, "Not found")
        return view

    async def options_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "view")
        target = self._target(request, view)
        name = request.path_params["field"]
        field = target.fields.get(name)
        writable = view.has_permission(request, "create") or view.has_permission(request, "edit")
        in_form = writable and name in target.form_fields
        in_filters = target is view and any(f.name == name for f in view.filters)
        if field is None or field.kind != "relation" or not (in_form or in_filters):
            raise HTTPException(404, "Not found")
        q = request.query_params.get("q", "").strip()
        return JSONResponse(await view.db.run(lambda s: target.options(s, request, field, q)))

    async def file_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "view")
        target = self._target(request, view)
        name = request.path_params["field"]
        if name not in target.file_fields or name not in target.form_fields:
            raise HTTPException(404, "Not found")

        def load(session: Any) -> str | None:
            obj = view.get_object(session, request, request.query_params.get("id", ""))
            if obj is not None and target is not view:
                row = request.query_params.get("row", "")
                obj = next((c for c in target.children(session, request, obj) if target.object_id(c) == row), None)
            return getattr(obj, name) if obj is not None else None

        stored = await view.db.run(load)
        storage = target.file_fields[name]
        if stored and (url := storage.url(stored)):
            return RedirectResponse(url, status_code=303, headers={"Cache-Control": "private, no-store"})
        path = storage.path(stored) if stored else None
        if path is None:
            raise HTTPException(404, "Not found")
        inline = path.suffix.lower() in IMAGES
        return FileResponse(
            path,
            filename=path.name,
            content_disposition_type="inline" if inline else "attachment",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )
