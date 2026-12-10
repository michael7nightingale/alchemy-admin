"""Request handlers, mixed into ``Admin``."""

# View attributes are normalized to plain names at startup, see views.py.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import inspect
import json
import logging
from datetime import date
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response

from . import importexport
from .auth import call
from .fields import parse, Field
from .forms import ValidationError, fingerprint
from .storage import IMAGES
from .views import ModelView

logger = logging.getLogger("alchemy_admin")


class Handlers:
    if TYPE_CHECKING:  # attributes come from Admin

        def __getattr__(self, name: str) -> Any: ...

    def database_error(self, exc: SQLAlchemyError) -> str:
        """Log the details; show them only if configured to."""
        logger.warning("database error: %s", exc, exc_info=True)
        if isinstance(exc, IntegrityError):
            if self.show_database_errors:
                return self.t("The database rejected the change: {error}", error=exc.orig)
            return self.t("The database rejected the change. A value may already exist or be required.")
        return self.t("Could not save because of a database error.")

    async def delete_orphans(self, request: Request) -> None:
        """Remove replaced files, only once the transaction is committed."""
        for storage, name in getattr(request.state, "orphans", []):
            try:
                await call(storage.delete, name)
            except Exception:
                logger.exception("could not delete file %s", name)

    # ---- auth and dashboard -----------------------------------------------

    async def login(self, request: Request) -> Response:
        if self.auth.login_url or await self.auth.current_user(request) == "":
            return self.redirect(request, "/")
        error, status = "", 200
        if request.method == "POST":
            form = await self.checked_form(request)
            username, password = str(form.get("username", "")), str(form.get("password", ""))
            client = request.client.host if request.client else ""
            account = f"{client}|{username.casefold()}"
            # Per account first, then a wider limit per address against password spraying.
            allowed = await self.rate_limiter.hit(account, self.max_login_attempts)
            if allowed:
                allowed = await self.rate_limiter.hit(client, self.max_login_attempts * 10)
            if not allowed:
                logger.warning("login blocked by rate limit: user=%r address=%s", username, client)
                return self.render(request, "login.html", 429, error=self.t("Too many attempts. Try again later."))
            identity = await self.auth.authenticate(request, username, password)
            if identity:
                logger.info("login: user=%r address=%s", identity, client)
                await self.rate_limiter.reset(account)
                request.session.clear()
                request.session["user"] = identity
                if self.session_store is not None:
                    request.session["sid"] = await self.session_store.create(identity, self.session_max_age)
                target = request.query_params.get("next", "")
                if target.startswith(self.base(request) + "/") and not target.startswith("//"):
                    return RedirectResponse(target, status_code=303)
                return self.redirect(request, "/")
            logger.warning("failed login: user=%r address=%s", username, client)
            error, status = self.t("Wrong username or password."), 401
        return self.render(request, "login.html", status, error=error)

    async def logout(self, request: Request) -> Response:
        await self.checked_form(request)
        if self.session_store is not None:
            await self.session_store.delete(request.session.get("sid", ""))
        request.session.clear()
        return self.redirect(request, "/login")

    async def index(self, request: Request) -> Response:
        await self.require_user(request)
        views = [v for v in self.views.values() if v.show_in_menu and v.has_permission(request, "view")]
        counts = []
        for view in (v for v in views if v.count_on_dashboard):
            count = await view.db.run(
                lambda s, v=view: s.scalar(select(func.count()).select_from(v.get_query(request).subquery()))
            )
            counts.append((view, count))

        def load(session: Any) -> tuple:
            extra = self.dashboard(session, request) if self.dashboard else {}
            recent = []
            if self.audit_model is not None:
                log = self.audit_model
                stmt = select(log).where(log.view.in_([v.slug for v in views]))
                for entry in session.scalars(stmt.order_by(log.id.desc()).limit(10)):
                    # Row-level access applies to the history too.
                    target = self.views[entry.view]
                    if target.get_object(session, request, entry.object_id) is not None:
                        recent.append(self._entry(entry))
            return extra, recent

        extra, recent = await self.db.run(load)
        return self.render(
            request, "dashboard.html", counts=counts, recent=recent,
            stats=[_stat(s) for s in extra.get("stats", [])],
            charts=[_chart(c) for c in extra.get("charts", [])],
            tables=extra.get("tables", []),
        )

    def _entry(self, entry: Any) -> dict:
        return {
            "user": entry.user, "action": entry.action, "view": entry.view, "object_id": entry.object_id,
            "label": entry.label, "changes": entry.changes or {},
            "time": entry.created_at.isoformat(sep=" ", timespec="seconds")[:19],
        }

    # ---- list -------------------------------------------------------------

    async def list_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "view")
        params = request.query_params

        def load(session: Any) -> tuple:
            filters = []
            for item in view.filters:
                selected, choices = [params.get(k, "") for k in item.keys], []
                if item.template == "relation":
                    related = view.related_view(view.fields[item.name].target)
                    found = [related.get_object(session, request, i) for i in params.getlist(item.keys[0]) if i]
                    selected = [view.option(o) for o in found if o is not None]
                elif item.template == "boolean":
                    choices = [("1", self.t("Yes")), ("0", self.t("No"))]
                elif item.template in ("choices", "radio"):
                    choices = item.get_choices(view, session, request)
                    if item.template == "choices":
                        selected = params.getlist(item.keys[0])
                elif item.template == "daterange":
                    choices = [(key, self.t(label)) for key, label, _ in item.presets]
                filters.append({"filter": item, "choices": choices, "selected": selected})
            return view.fetch_page(session, request, params), filters

        page, filters = await view.db.run(load)
        root = f"{self.base(request)}/{view.slug}"

        def url(**changes: Any) -> str:
            query = [(k, v) for k, v in params.multi_items() if k not in changes and v != ""]
            query += [(k, v) for k, v in changes.items() if v not in ("", None)]
            return root + ("?" + urlencode(query) if query else "")

        chips = []
        for entry in filters:
            item, selected = entry["filter"], entry["selected"]
            if not item.active(params):
                continue
            names = dict(entry["choices"])
            if item.template == "relation":
                text = ", ".join(o["label"] for o in selected)
            elif item.template == "boolean":
                text = names.get(selected[0], selected[0])
            elif item.template == "choices":
                text = ", ".join(names.get(v, v) for v in selected)
            elif item.template in ("range", "daterange"):
                preset = names.get(selected[2]) if item.template == "daterange" else None
                text = preset or f"{selected[0] or '…'} – {selected[1] or '…'}"
            else:
                text = names.get(selected[0], selected[0])
            chips.append({"label": item.label, "text": text, "url": url(page=None, **dict.fromkeys(item.keys))})
        can = {p: view.has_permission(request, p) for p in ("create", "edit", "delete", "export", "import")}
        narrowed = any(params.get(k) for k in ("q", "sort", "tab")) or any(f.active(params) for f in view.filters)
        editable = view.list_editable if can["edit"] else []
        return self.render(
            request, view.list_template, view=view, page=page, filters=filters, params=params, url=url, chips=chips,
            actions=view.actions(request), row_actions=view.actions(request, "row"),
            toolbar=view.actions(request, "toolbar"), query=urlencode(params.multi_items()),
            active_filters=sum(1 for f in view.filters if f.active(params)), editable=editable,
            sortable_rows=bool(view.ordering_field and can["edit"] and not narrowed), can=can,
        )

    async def bulk_update_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "edit")
        form = await self.checked_form(request)
        if not view.list_editable:
            raise HTTPException(404, "Not found")
        back = f"/{view.slug}" + (f"?{request.url.query}" if request.url.query else "")
        try:
            count = await view.db.run(lambda s: view.update_rows(s, request, form))
        except ValidationError as exc:
            return self.redirect(request, back, "; ".join(exc.errors.values()), "error")
        except SQLAlchemyError as exc:
            return self.redirect(request, back, self.database_error(exc), "error")
        if count:
            ids = [form[k] for k in form if k.startswith("edit-") and k.endswith("-_id")]
            await view.after_commit(request, "update", ids)
        return self.redirect(request, back, self.t("Saved rows: {n}", n=count))

    async def reorder_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "edit")
        form = await self.checked_form(request)
        if not view.ordering_field:
            raise HTTPException(404, "Not found")
        page = int(form.get("page", "1")) if str(form.get("page", "1")).isdigit() else 1
        await view.db.run(lambda s: view.reorder(s, request, form.getlist("id"), page))
        return self.redirect(request, f"/{view.slug}?page={page}", self.t("Order saved."))

    # ---- create and edit --------------------------------------------------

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

        def widgets(target: ModelView, values: dict, locked: bool, new: bool, prefix: str,
                    inline: str = "", row_id: str = "", current: dict | None = None) -> list:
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
                items.append({
                    "was": was,
                    "field": field, "name": key, "value": values[name], "file_url": file_url,
                    "readonly": locked or target.is_readonly(name, new), "error": errors.get(key, ""),
                    "options_url": f"{scope}/options/{name}",
                    "show_if": (prefix + field.condition[0], json.dumps(field.condition[1])) if field.condition else None,
                    "slug_from": prefix + field.slug_from if field.slug_from and new else "",
                })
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

            def block(inline: ModelView, parent_obj: Any, prefix: str, depth: int, path: str,
                      parent_editable: bool) -> dict:
                url_path = f"{path}.{inline.relation}" if path else inline.relation
                can_edit = parent_editable and inline.has_permission(request, "edit")
                can_add = parent_editable and inline.has_permission(request, "create")
                placeholder = f"__i{depth}__"

                def row(index: str, row_id: str, row_values: dict, locked: bool, new: bool, child: Any = None,
                        delete: bool = False, current: dict | None = None) -> dict:
                    row_prefix = inline.row_prefix(prefix, index)
                    return {
                        "prefix": row_prefix, "id": row_id, "delete": delete,
                        "widgets": widgets(inline, row_values, locked, new, row_prefix, url_path, row_id, current),
                        "nested": [
                            block(nested, child, row_prefix, depth + 1, url_path, can_add if new else can_edit)
                            for nested in inline.inlines if nested.has_permission(request, "view")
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
                        rows.append(row(i, "" if new else form[row_prefix + "_id"], filled,
                                        not (can_add if new else can_edit), new, child,
                                        bool(form.get(row_prefix + "_delete")), stored))
                indexes = [int(i) for i in inline.row_indexes(form or {}, prefix)]
                return {
                    "name": inline.relation, "title": inline.name_plural, "rows": rows, "stacked": inline.stacked,
                    # the blank row of a block that is itself blank is enough: no recursion without a template
                    "blank": row(placeholder, "", inline.form_values(None), False, True),
                    "placeholder": placeholder, "can_add": can_add,
                    "can_delete": parent_editable and inline.has_permission(request, "delete"),
                    "next": 1 + max(indexes, default=len(rows)),
                }

            inlines = [
                block(inline, obj, "", 1, "", editable)
                for inline in view.inlines if inline.has_permission(request, "view")
            ]
            title = self.t("New {name}", name=view.name) if created else view.label(obj)
            return main, inlines, title

        main, inlines, title = await view.db.run(load)
        by_name = {w["name"]: w for w in main}
        tabs = [
            (title_, [(section, [[by_name[n] for n in line if n in by_name] for line in lines])
                      for section, lines in parts])
            for title_, parts in view.tabs
        ]
        blocks, every = list(inlines), list(main)
        while blocks:
            blank = blocks.pop()["blank"]
            every += blank["widgets"]
            blocks += blank["nested"]
        return self.render(
            request, view.form_template, 400 if errors else 200, view=view, widgets=main, tabs=tabs,
            inlines=inlines, errors=errors, title=title, object_id=object_id, editable=editable, created=created,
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

    # ---- actions ----------------------------------------------------------

    async def action_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "view")
        form = await self.checked_form(request)
        if run := str(form.get("run", "")):  # a row, detail or toolbar button
            name, _, object_id = run.partition("|")
            ids = [object_id] if object_id else []
            locations = ("row", "detail") if object_id else ("toolbar",)
        else:
            name, ids = str(form.get("action", "")), form.getlist("id")
            locations = ("bulk",)
            if not ids:
                return self.redirect(request, f"/{view.slug}", self.t("Select at least one record."), "error")
        meta = next((m for loc in locations if (m := view.actions(request, loc).get(name))), None)
        if meta is None:
            raise HTTPException(403, "Unknown or forbidden action")

        if name == "edit_selected":
            return await self._bulk_edit(request, view, form, ids)
        data: dict[str, Any] = {}
        errors: dict[str, str] = {}
        if meta["form"]:
            if form.get("_confirmed"):
                for item in meta["form"]:
                    try:
                        data[item.name] = _action_value(item, str(form.get("data-" + item.name, "")))
                    except ValueError:
                        errors[item.name] = self.t("This field is required." if not form.get("data-" + item.name)
                                                   else "Wrong value.")
            if errors or not form.get("_confirmed"):
                return self.render(
                    request, "action.html", 400 if errors else 200, view=view, meta=meta, name=name, ids=ids,
                    run=str(form.get("run", "")), errors=errors, values=form,
                )
        return await self._run_action(request, view, name, ids, data, meta)

    async def _bulk_edit(self, request: Request, view: ModelView, form: Any, ids: list) -> Response:
        names = [n for n in view.bulk_edit_fields if n in view.form_fields]
        chosen = [n for n in names if form.get("apply-" + n)]
        errors: dict[str, str] = {}
        if form.get("_confirmed"):
            if not chosen:
                errors[""] = self.t("Tick at least one field to change.")
            else:
                try:
                    count = await view.db.run(
                        lambda s: view.update_selected(s, request, [str(i) for i in ids], chosen, form)
                    )
                except ValidationError as exc:
                    errors = exc.errors
                except SQLAlchemyError as exc:
                    errors = {"": self.database_error(exc)}
                else:
                    await self.delete_orphans(request)
                    await view.after_commit(request, "update", [str(i) for i in ids])
                    return self.redirect(request, f"/{view.slug}", self.t("Saved rows: {n}", n=count))

        def load(session: Any) -> list:
            values = view.form_values(None)
            view.refill(session, request, values, form, False, "bulk-")
            return [{
                "field": view.fields[n], "name": "bulk-" + n, "value": values[n], "readonly": False,
                "error": errors.get(n, ""), "was": "", "file_url": "", "show_if": None, "slug_from": "",
                "options_url": f"{self.base(request)}/{view.slug}/options/{n}", "apply": n in chosen,
                "options": [view.option(o) for o in session.scalars(
                    view.related_view(view.fields[n].target).get_query(request).limit(200)).unique()
                ] if view.fields[n].style == "checkboxes" else [],
            } for n in names]

        widgets_ = await view.db.run(load)
        return self.render(request, "bulk_edit.html", 400 if errors else 200, view=view, ids=ids,
                           widgets=widgets_, errors=errors)

    async def _run_action(self, request: Request, view: ModelView, name: str, ids: list, data: dict,
                          meta: dict | None = None) -> Response:
        if meta is None and name not in view.actions(request):
            raise HTTPException(403, "Unknown or forbidden action")
        toolbar = meta is not None and not ids and "toolbar" in meta["location"]

        def work(session: Any) -> Any:
            method = getattr(view, name)
            args: list = [session]
            if not toolbar:
                found = [view.get_object(session, request, str(i)) for i in ids]
                args.append([o for o in found if o is not None])
            args.append(request)
            if meta and meta["form"]:
                args.append(data)
            result = method(*args)
            if name != "delete_selected" and not toolbar:
                for obj in args[1]:
                    self.record(session, request, view, name, view.object_id(obj), view.label(obj))
            session.flush()
            return result

        back = f"/{view.slug}"
        try:
            result = await view.db.run(work)
        except ValidationError as exc:
            return self.redirect(request, back, "; ".join(exc.errors.values()), "error")
        except IntegrityError:
            logger.info("action %s on %s hit a constraint", name, view.slug, exc_info=True)
            return self.redirect(request, back, self.t("Other records still depend on this one."), "error")
        except SQLAlchemyError:
            logger.exception("action %s on %s failed", name, view.slug)
            return self.redirect(request, back, self.t("The action failed with a database error."), "error")
        await self.delete_orphans(request)
        await view.after_commit(request, "delete" if name == "delete_selected" else name, [str(i) for i in ids])
        if isinstance(result, Response):
            return result
        return self.redirect(request, back, result or self.t("Done."))

    # ---- import and export ------------------------------------------------

    async def export_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "export")
        fmt = "json" if request.query_params.get("format") == "json" else "csv"
        body = await view.db.run(
            lambda s: importexport.export(view, s, request, request.query_params, fmt)
        )
        media = "application/json" if fmt == "json" else "text/csv; charset=utf-8"
        return Response(body, media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{view.slug}.{fmt}"'})

    async def import_view(self, request: Request) -> Response:
        view = await self.view_or_404(request, "import")
        error = ""
        if request.method == "POST":
            form = await self.checked_form(request, max_files=1)
            upload = form.get("file")
            try:
                if not getattr(upload, "filename", "") or upload.size > 5 * 1024 * 1024:
                    raise ValidationError(self.t("Choose a CSV file up to 5 MB."))
                text = (await upload.read()).decode("utf-8-sig")
                created, updated = await view.db.run(
                    lambda s: importexport.import_csv(view, s, request, text)
                )
            except ValidationError as exc:
                error = "; ".join(exc.errors.values())
            except UnicodeDecodeError:
                error = self.t("The file must be UTF-8.")
            except SQLAlchemyError as exc:
                error = self.database_error(exc)
            else:
                await view.after_commit(request, "import", [])
                message = self.t("Imported: {created} new, {updated} updated.", created=created, updated=updated)
                return self.redirect(request, f"/{view.slug}", message)
        columns = [view.fields[n].label for n in view.form_fields if view.fields[n].kind != "file"]
        return self.render(request, "import.html", 400 if error else 200, view=view, error=error, columns=columns)

    # ---- search, options, files, pages ------------------------------------

    async def search_view(self, request: Request) -> Response:
        """Command palette: matching sections, then matching records."""
        await self.require_user(request)
        q = request.query_params.get("q", "").strip()
        results = [
            {"title": item["title"], "group": self.t("Menu"), "url": item["url"]}
            for items in self.menu(request).values() for item in items if q.lower() in item["title"].lower()
        ]
        if len(q) >= 2:
            for view in list(self.views.values()):
                if not (view.search_in_palette and view.search_fields and view.show_in_menu
                        and view.has_permission(request, "view")):
                    continue

                def load(session: Any, view: ModelView = view) -> list:
                    stmt = view.search_query(view.get_query(request), q).limit(5)
                    return [(view.object_id(o), view.label(o)) for o in session.scalars(stmt).unique()]

                for object_id, label in await view.db.run(load):
                    url = f"{self.base(request)}/{view.slug}/edit?" + urlencode({"id": object_id})
                    results.append({"title": label, "group": view.name_plural, "url": url})
        return JSONResponse(results[:40])

    def _target(self, request: Request, view: ModelView) -> ModelView:
        for relation in filter(None, request.path_params.get("relation", "").split(".")):
            view = next((i for i in view.inlines
                         if i.relation == relation and i.has_permission(request, "view")), None)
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
            path, filename=path.name, content_disposition_type="inline" if inline else "attachment",
            headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
        )

    async def page_view(self, request: Request) -> Response:
        await self.require_user(request)
        page = self.pages.get(request.path_params["page"].strip("/"))
        if page is None:
            raise HTTPException(404, "Page not found")
        if page.permission is not None and not page.permission(request):
            raise HTTPException(403, "You do not have permission to do this")
        if request.method == "POST":
            await self.checked_form(request)
        if inspect.iscoroutinefunction(page.handler):
            result = await page.handler(request)
        else:
            result = await call(page.handler, request)
        if isinstance(result, Response):
            return result
        return self.render(request, page.template, page=page, **(result or {}))


def _action_value(item: Any, raw: str) -> Any:
    if item.kind == "boolean":
        return raw == "1"
    if not raw:
        if item.required:
            raise ValueError("required")
        return None
    if item.kind == "number":
        return parse(Field(item.name, item.label, "decimal"), raw)
    if item.kind == "date":
        return date.fromisoformat(raw)
    if item.kind == "select" and raw not in {k for k, _ in item.choices}:
        raise ValueError("unknown choice")
    return raw


def _stat(item: Any) -> dict:
    return item if isinstance(item, dict) else {"title": item[0], "value": item[1]}


def _chart(item: Any) -> dict:
    """Accepts ``(title, [(label, value)])`` or a dict with ``labels`` and ``datasets``."""
    if not isinstance(item, dict):
        title, rows = item
        item = {"title": title, "labels": [label for label, _ in rows],
                "datasets": [{"label": title, "data": [value for _, value in rows]}]}
    config = {"type": item.get("type", "bar"), "labels": item["labels"], "datasets": item["datasets"]}
    return {"title": item["title"], "config": json.dumps(config, default=float)}
