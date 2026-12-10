"""Custom actions and bulk editing."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import logging
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from ..fields import Field, parse
from ..forms import ValidationError
from ..views import ModelView

logger = logging.getLogger("alchemy_admin")


class ActionHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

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
                        errors[item.name] = self.t(
                            "This field is required." if not form.get("data-" + item.name) else "Wrong value."
                        )
            if errors or not form.get("_confirmed"):
                return self.render(
                    request,
                    "action.html",
                    400 if errors else 200,
                    view=view,
                    meta=meta,
                    name=name,
                    ids=ids,
                    run=str(form.get("run", "")),
                    errors=errors,
                    values=form,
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
            return [
                {
                    "field": view.fields[n],
                    "name": "bulk-" + n,
                    "value": values[n],
                    "readonly": False,
                    "error": errors.get(n, ""),
                    "was": "",
                    "file_url": "",
                    "show_if": None,
                    "slug_from": "",
                    "options_url": f"{self.base(request)}/{view.slug}/options/{n}",
                    "apply": n in chosen,
                    "options": [
                        view.option(o)
                        for o in session.scalars(
                            view.related_view(view.fields[n].target).get_query(request).limit(200)
                        ).unique()
                    ]
                    if view.fields[n].style == "checkboxes"
                    else [],
                }
                for n in names
            ]

        widgets_ = await view.db.run(load)
        return self.render(
            request, "bulk_edit.html", 400 if errors else 200, view=view, ids=ids, widgets=widgets_, errors=errors
        )

    async def _run_action(
        self, request: Request, view: ModelView, name: str, ids: list, data: dict, meta: dict | None = None
    ) -> Response:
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
