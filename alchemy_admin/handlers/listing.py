"""The list page, inline editing of cells and row ordering."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response

from ..forms import ValidationError

logger = logging.getLogger("alchemy_admin")


class ListHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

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
            request,
            view.list_template,
            view=view,
            page=page,
            filters=filters,
            params=params,
            url=url,
            chips=chips,
            actions=view.actions(request),
            row_actions=view.actions(request, "row"),
            toolbar=view.actions(request, "toolbar"),
            query=urlencode(params.multi_items()),
            active_filters=sum(1 for f in view.filters if f.active(params)),
            editable=editable,
            sortable_rows=bool(view.ordering_field and can["edit"] and not narrowed),
            can=can,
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
