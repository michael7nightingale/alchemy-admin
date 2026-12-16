"""Dashboard, custom pages and the command palette."""

import inspect
import json
import logging
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from sqlalchemy import func, select
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..auth import call
from ..views import ModelView

logger = logging.getLogger("alchemy_admin")


def _is_async_callable(fn: Any) -> bool:
    if inspect.iscoroutinefunction(fn):
        return True
    return callable(fn) and inspect.iscoroutinefunction(type(fn).__call__)


class PageHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

        def __getattr__(self, name: str) -> Any: ...

    async def index(self, request: Request) -> Response:
        await self.require_user(request)
        views = [v for v in self.views.values() if v.show_in_menu and v.has_permission(request, "view")]
        counts = []
        for view in (v for v in views if v.count_on_dashboard):
            count = await view.db.run(
                lambda s, v=view: s.scalar(select(func.count()).select_from(v.get_query(request).subquery()))
            )
            counts.append((view, count))

        is_async_dashboard = self.dashboard is not None and _is_async_callable(self.dashboard)
        if is_async_dashboard and not self.db.is_async:
            raise TypeError("async dashboard requires an async SQLAlchemy engine or async_sessionmaker")

        def load_recent(session: Any) -> list[dict]:
            recent: list[dict] = []
            if self.audit_model is not None:
                log = self.audit_model
                stmt = select(log).where(log.view.in_([v.slug for v in views]))
                for entry in session.scalars(stmt.order_by(log.id.desc()).limit(10)):
                    # Row-level access applies to the history too.
                    target = self.views[entry.view]
                    if target.get_object(session, request, entry.object_id) is not None:
                        recent.append(self._entry(entry))
            return recent

        if is_async_dashboard and self.dashboard is not None:
            async with self.db.factory() as async_session:
                extra = await self.dashboard(async_session, request)
                recent = await async_session.run_sync(load_recent) if self.audit_model is not None else []
        else:

            def load(session: Any) -> tuple:
                extra = self.dashboard(session, request) if self.dashboard else {}
                return extra, load_recent(session)

            extra, recent = await self.db.run(load)
        return self.render(
            request,
            "dashboard.html",
            counts=counts,
            recent=recent,
            stats=[_stat(s) for s in extra.get("stats", [])],
            charts=[_chart(c) for c in extra.get("charts", [])],
            tables=extra.get("tables", []),
        )

    def _entry(self, entry: Any) -> dict:
        return {
            "user": entry.user,
            "action": entry.action,
            "view": entry.view,
            "object_id": entry.object_id,
            "label": entry.label,
            "changes": entry.changes or {},
            "time": entry.created_at.isoformat(sep=" ", timespec="seconds")[:19],
        }

    async def search_view(self, request: Request) -> Response:
        """Command palette: matching sections, then matching records."""
        await self.require_user(request)
        q = request.query_params.get("q", "").strip()
        results = [
            {"title": item["title"], "group": self.t("Menu"), "url": item["url"]}
            for items in self.menu(request).values()
            for item in items
            if q.lower() in item["title"].lower()
        ]
        if len(q) >= 2:
            for view in list(self.views.values()):
                if not (
                    view.search_in_palette
                    and view.search_fields
                    and view.show_in_menu
                    and view.has_permission(request, "view")
                ):
                    continue

                def load(session: Any, view: ModelView = view) -> list:
                    stmt = view.search_query(view.get_query(request), q).limit(5)
                    return [(view.object_id(o), view.label(o)) for o in session.scalars(stmt).unique()]

                for object_id, label in await view.db.run(load):
                    url = f"{self.base(request)}/{view.slug}/edit?" + urlencode({"id": object_id})
                    results.append({"title": label, "group": view.name_plural, "url": url})
        return JSONResponse(results[:40])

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


def _stat(item: Any) -> dict:
    return item if isinstance(item, dict) else {"title": item[0], "value": item[1]}


def _chart(item: Any) -> dict:
    """Accepts ``(title, [(label, value)])`` or a dict with ``labels`` and ``datasets``."""
    if not isinstance(item, dict):
        title, rows = item
        item = {
            "title": title,
            "labels": [label for label, _ in rows],
            "datasets": [{"label": title, "data": [value for _, value in rows]}],
        }
    config = {"type": item.get("type", "bar"), "labels": item["labels"], "datasets": item["datasets"]}
    return {"title": item["title"], "config": json.dumps(config, default=float)}
