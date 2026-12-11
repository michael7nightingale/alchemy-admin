"""The ``Admin`` object: configuration, registration, mounting and shared request helpers."""

import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, PackageLoader, PrefixLoader, select_autoescape
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .auth import AnonymousAuth, AuthBackend, PasswordAuth, SimpleAuth  # noqa: F401
from .db import Database
from .handlers import Handlers
from .i18n import LANGUAGES
from .security import BodyLimit, MemoryRateLimiter, RateLimiter, SessionStore
from .storage import FileStorage
from .theme import CLASSES, ICON_ALIASES, colors_css, page_range
from .views import ModelView, default_label

logger = logging.getLogger("alchemy_admin")
STATIC = Path(__file__).parent / "static"
RESERVED = ("login", "logout", "static", "assets", "search", "pages")
CSP = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'"


@dataclass
class Page:
    path: str
    title: str
    handler: Callable
    template: str
    icon: str
    category: str
    permission: Callable | None


class Admin(Handlers):
    def __init__(
        self,
        bind: Any,
        *,
        secret_key: str,
        authenticate: Callable | None = None,
        auth_backend: AuthBackend | None = None,
        allow_anonymous: bool = False,
        title: str = "Admin",
        primary_color: str | None = None,
        https_only: bool = False,
        session_max_age: int = 8 * 3600,
        cookie_name: str = "alchemy_admin",
        dashboard: Callable | None = None,
        language: str = "en",
        translations: dict[str, str] | None = None,
        max_login_attempts: int = 5,
        lockout_seconds: int = 300,
        templates_dir: str | Path | None = None,
        static_dir: str | Path | None = None,
        extra_css: tuple[str, ...] = (),
        extra_js: tuple[str, ...] = (),
        content_security_policy: str = CSP,
        environment: tuple[str, str] | None = None,
        audit_model: type | None = None,
        logo: str | None = None,
        load_user: Callable | None = None,
        rate_limiter: RateLimiter | None = None,
        session_store: SessionStore | None = None,
        max_request_size: int = 25 * 1024 * 1024,
        show_database_errors: bool = False,
    ):
        """
        Args:
            bind: ``Engine``, ``AsyncEngine``, ``sessionmaker`` or ``async_sessionmaker``.
            secret_key: signs the session cookie.
            authenticate: ``(username, password) -> bool | str``, sync or async.
            auth_backend: an ``AuthBackend`` instance, instead of ``authenticate``.
            allow_anonymous: explicitly disable login (local development only).
            title: shown in the sidebar and on the login page.
            primary_color: any CSS color; shades are derived from it.
            https_only: set True in production so the cookie requires HTTPS.
            session_max_age: seconds before the user has to sign in again.
            cookie_name: change it to run several admins on one host.
            dashboard: ``(session, request) -> {"stats": [...], "charts": [...], "tables": [...]}``.
            language: ``"en"``, ``"ru"`` or your own together with ``translations``.
            translations: overrides keyed by the English string.
            max_login_attempts: failed attempts per IP before a lockout.
            lockout_seconds: length of that window.
            templates_dir: files here override built-in templates of the same name.
            static_dir: served at ``<admin>/assets``.
            extra_css: stylesheet URLs added to every page.
            extra_js: script URLs added to every page.
            content_security_policy: replaces the default policy.
            environment: header badge, e.g. ``("Production", "red")``.
            audit_model: a model using ``AuditLogMixin`` to record history.
            logo: image URL for the sidebar.
            load_user: ``(identity) -> user | None`` checked on every request; None signs out.
            rate_limiter: login attempt counter; per process by default.
            session_store: server-side sessions that ``revoke`` can end.
            max_request_size: largest accepted request body in bytes.
            show_database_errors: show driver messages to admin users (they may reveal data).
        """
        if auth_backend is None:
            if authenticate is not None:
                auth_backend = PasswordAuth(authenticate, load_user)
            elif allow_anonymous:
                auth_backend = AnonymousAuth()
            else:
                raise ValueError("pass authenticate=..., auth_backend=... or allow_anonymous=True")
        if not secret_key:
            raise ValueError("secret_key must not be empty")
        if len(secret_key) < 32:
            logger.warning("secret_key is shorter than 32 characters; use a long random value in production")
        self.session_store = session_store
        self.session_max_age = session_max_age
        self.show_database_errors = show_database_errors
        self.db = Database(bind)
        self.auth = auth_backend
        self.title = title
        self.dashboard = dashboard
        self.language = language
        self.strings = {**LANGUAGES.get(language, {}), **(translations or {})}
        self.max_login_attempts = max_login_attempts
        self.rate_limiter = rate_limiter or MemoryRateLimiter(lockout_seconds)
        self.audit_model = audit_model
        self.environment = environment
        self.logo = logo
        self.views: dict[str, ModelView] = {}
        self.pages: dict[str, Page] = {}
        self.links: list[dict] = []
        self.headers = {
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Cache-Control": "no-store",
            "Content-Security-Policy": content_security_policy,
        }

        loaders: list = [PackageLoader("alchemy_admin")]
        if templates_dir:
            loaders.insert(0, FileSystemLoader(templates_dir))
        # "alchemy_admin/x.html" always means the built-in file, so overrides can extend it.
        loaders.append(PrefixLoader({"alchemy_admin": PackageLoader("alchemy_admin")}))
        self.env = Environment(loader=ChoiceLoader(loaders), autoescape=select_autoescape(default=True))
        template_globals: dict[str, Any] = self.env.globals
        template_globals.update(
            t=self.t,
            icons=ICON_ALIASES,
            cls=CLASSES,
            page_range=page_range,
            colors=colors_css(primary_color),
            extra_css=extra_css,
            extra_js=extra_js,
        )

        routes: list[Any] = [Mount("/static", StaticFiles(directory=STATIC), name="static")]
        if static_dir:
            routes.append(Mount("/assets", StaticFiles(directory=static_dir), name="assets"))
        get_post = ["GET", "POST"]
        routes += [
            Route("/", self.index),
            Route("/login", self.login, methods=get_post),
            Route("/logout", self.logout, methods=["POST"]),
            Route("/search", self.search_view),
            Route("/pages/{page:path}", self.page_view, methods=get_post),
            Route("/{slug}", self.list_view),
            Route("/{slug}/new", self.form_view, methods=get_post),
            Route("/{slug}/edit", self.form_view, methods=get_post),
            Route("/{slug}/delete", self.delete_view, methods=get_post),
            Route("/{slug}/action", self.action_view, methods=["POST"]),
            Route("/{slug}/bulk-update", self.bulk_update_view, methods=["POST"]),
            Route("/{slug}/reorder", self.reorder_view, methods=["POST"]),
            Route("/{slug}/import", self.import_view, methods=get_post),
            Route("/{slug}/export", self.export_view),
            Route("/{slug}/history", self.history_view),
            Route("/{slug}/options/{field}", self.options_view),
            Route("/{slug}/inline/{relation}/options/{field}", self.options_view),
            Route("/{slug}/file/{field}", self.file_view),
            Route("/{slug}/inline/{relation}/file/{field}", self.file_view),
        ]
        self.app = Starlette(
            routes=routes,
            middleware=[
                Middleware(
                    SessionMiddleware,
                    secret_key=secret_key,
                    session_cookie=cookie_name,
                    same_site="lax",
                    https_only=https_only,
                    max_age=session_max_age,
                ),
                Middleware(BodyLimit, max_size=max_request_size),
            ],
            exception_handlers={HTTPException: self.on_http_error},  # ty: ignore[invalid-argument-type]
        )

    def t(self, text: str, **values: Any) -> str:
        text = self.strings.get(text, text)
        return text.format(**values) if values else text

    # ---- registration and mounting ----------------------------------------

    def register(self, *views: type[ModelView] | ModelView) -> None:
        for item in views:
            view = item() if isinstance(item, type) else item
            if view.slug in self.views or view.slug in RESERVED:
                if type(view).slug:  # chosen by the developer, so do not silently change it
                    raise ValueError(f"duplicate or reserved slug: {view.slug}")
                number = 2
                while f"{view.slug}-{number}" in self.views:
                    number += 1
                view.slug = f"{view.slug}-{number}"
            view.admin = self
            pending: list[Any] = list(view.inlines)
            while pending:
                inline = pending.pop()
                inline.admin = self
                pending.extend(inline.inlines)
            self.views[view.slug] = view
            parts: list[Any] = [view, *view.inlines]
            storages = [s for v in parts for s in v.file_fields.values()]
            if any(not isinstance(s, FileStorage) for s in storages):  # remote files are redirected to https
                policy = self.headers["Content-Security-Policy"]
                if "img-src 'self' data: blob:;" in policy:
                    self.headers["Content-Security-Policy"] = policy.replace("blob:;", "blob: https:;")

    def auto_register(self, base: Any, *, exclude: tuple[type, ...] = (), **options: Any) -> list[ModelView]:
        """Register a default view for every model of a declarative ``base`` that has none yet.

        ``options`` are ``ModelView`` attributes applied to all of them (e.g. ``category="Data"``).
        """
        added = []
        mappers = sorted(base.registry.mappers, key=lambda m: m.class_.__name__)
        for mapper in mappers:
            model = mapper.class_
            if model in exclude or model is self.audit_model or self.view_for(model):
                continue
            view = type(f"{model.__name__}View", (ModelView,), {"model": model, **options})()
            self.register(view)
            added.append(view)
        return added

    def add_page(
        self,
        path: str,
        title: str,
        handler: Callable,
        *,
        template: str,
        icon: str = "article",
        category: str = "",
        permission: Callable | None = None,
    ) -> None:
        """A custom page. ``handler(request)`` returns template context or a Response."""
        path = path.strip("/")
        self.pages[path] = Page(path, title, handler, template, icon, category, permission)

    def add_link(self, title: str, url: str, *, icon: str = "open_in_new", category: str = "") -> None:
        self.links.append({"title": title, "url": url, "icon": icon, "category": category})

    def mount(self, app: Any, path: str = "/admin") -> None:
        """Mount into FastAPI or Starlette."""
        app.mount(path.rstrip("/"), self.app)

    def litestar_handler(self, path: str = "/admin") -> Any:
        """Route handler for Litestar: ``Litestar([admin.litestar_handler()])``."""
        from litestar import asgi
        from litestar.types import Receive, Scope, Send

        path = path.rstrip("/")

        @asgi(path, is_mount=True, copy_scope=True)
        async def admin_app(scope: Scope, receive: Receive, send: Send) -> None:
            # Litestar passes the remainder with a trailing slash and no root_path.
            inner: dict[str, Any] = dict(scope)
            root = inner.get("root_path", "") + path
            inner["root_path"] = root
            inner["path"] = root + (inner["path"].rstrip("/") or "/")
            await self.app(inner, receive, send)  # ty: ignore[invalid-argument-type]

        return admin_app

    # ---- shared helpers ---------------------------------------------------

    def _uses_sessions(self) -> bool:
        own_login = self.auth.login_url is None and not isinstance(self.auth, AnonymousAuth)
        return self.session_store is not None and own_login

    async def revoke(self, identity: str) -> None:
        """Sign a user out everywhere. Needs ``session_store``."""
        if self.session_store is None:
            raise RuntimeError("pass session_store=... to be able to revoke sessions")
        await self.session_store.revoke(identity)

    def visible(self, session: Any, request: Request, items: list) -> list:
        """Related records the user may see, according to ``get_query`` of their view."""
        result = []
        for item in items:
            view = self.view_for(type(item))
            if view is None or not view.restricted:
                result.append(item)
                continue
            key = (view.slug, view.object_id(item))
            if key not in request.state.visible:
                request.state.visible[key] = view.get_object(session, request, key[1]) is not None
            if request.state.visible[key]:
                result.append(item)
        return result

    def view_for(self, model: type) -> ModelView | None:
        return next((v for v in self.views.values() if v.model is model), None)

    def label_for(self, obj: Any) -> str:
        view = self.view_for(type(obj))
        return view.label(obj) if view else default_label(obj)

    @staticmethod
    def split_id(parts: int, object_id: str) -> list[str] | None:
        """A URL id back into primary key values; composite keys are JSON arrays."""
        if parts == 1:
            return [object_id]
        try:
            raw = json.loads(object_id)
        except ValueError:
            return None
        return raw if isinstance(raw, list) and len(raw) == parts else None

    def user_name(self, request: Request) -> str:
        user = getattr(request.state, "admin_user", None)
        return str(user) if user else ""

    def record(
        self,
        session: Any,
        request: Request,
        view: ModelView,
        action: str,
        object_id: str,
        label: str,
        changes: dict | None = None,
    ) -> None:
        if self.audit_model is None:
            return
        session.add(
            self.audit_model(
                user=self.user_name(request)[:255],
                action=action[:50],
                view=view.slug,
                object_id=object_id[:255],
                label=label[:255],
                changes=changes or None,
            )
        )

    def base(self, request: Request) -> str:
        return request.scope.get("root_path", "").rstrip("/")

    def redirect(self, request: Request, path: str, message: str = "", level: str = "success") -> Response:
        if message:
            request.session["flash"] = [level, message[:1000]]
        return RedirectResponse(self.base(request) + path, status_code=303)

    def menu(self, request: Request) -> dict[str, list[dict]]:
        base, current = self.base(request), request.scope["path"]
        groups: dict[str, list[dict]] = {}

        badges = getattr(request.state, "badges", {})

        def add(category: str, title: str, url: str, icon: str, badge: Any = None) -> None:
            active = current == url or current.startswith(url + "/")
            item = {"title": title, "url": url, "icon": icon, "active": active, "badge": badge}
            groups.setdefault(category, []).append(item)

        for view in self.views.values():
            if view.show_in_menu and view.has_permission(request, "view"):
                add(view.category, view.name_plural, f"{base}/{view.slug}", view.icon, badges.get(view.slug))
        for page in self.pages.values():
            if page.permission is None or page.permission(request):
                add(page.category, page.title, f"{base}/pages/{page.path}", page.icon)
        for link in self.links:
            add(link["category"], link["title"], link["url"], link["icon"])
        return groups

    def render(self, request: Request, template: str, status: int = 200, **context: Any) -> Response:
        session = request.session
        csrf = session.get("csrf")
        if not csrf:
            csrf = session["csrf"] = secrets.token_urlsafe(32)
        signed_in = hasattr(request.state, "admin_user")
        html = self.env.get_template(template).render(
            admin=self,
            request=request,
            base=self.base(request),
            csrf=csrf,
            menu=self.menu(request) if signed_in else {},
            user=self.user_name(request) if signed_in else "",
            current_path=request.scope["path"],
            flash=session.pop("flash", None),
            **context,
        )
        return HTMLResponse(html, status_code=status, headers=self.headers)

    async def on_http_error(self, request: Request, exc: HTTPException) -> Response:
        if exc.status_code == 401:
            target = request.scope["path"]
            if request.url.query:
                target += "?" + request.url.query
            login = self.auth.login_url or self.base(request) + "/login"
            return RedirectResponse(f"{login}?{urlencode({'next': target})}", status_code=303)
        return self.render(request, "error.html", exc.status_code, code=exc.status_code, detail=self.t(exc.detail))

    async def require_user(self, request: Request) -> None:
        user = await self.auth.current_user(request)
        if user is not None and self._uses_sessions():
            session_id = request.session.get("sid", "")
            assert self.session_store is not None
            if await self.session_store.get(session_id) != request.session.get("user"):
                user = None
        if user is None:
            raise HTTPException(401)
        request.state.orphans = []
        request.state.conflicts = set()
        request.state.visible = {}
        request.state.admin_user = user
        request.state.badges = {}
        for view in self.views.values():
            overridden = type(view).nav_badge is not ModelView.nav_badge
            if overridden and view.show_in_menu and view.has_permission(request, "view"):

                def count(session: Any, view: ModelView = view) -> Any:
                    return view.nav_badge(session, request)

                request.state.badges[view.slug] = await view.db.run(count)

    async def view_or_404(self, request: Request, permission: str) -> ModelView:
        await self.require_user(request)
        view = self.views.get(request.path_params["slug"])
        if view is None:
            raise HTTPException(404, "Page not found")
        if not view.has_permission(request, "view") or not view.has_permission(request, permission):
            raise HTTPException(403, "You do not have permission to do this")
        return view

    async def checked_form(self, request: Request, max_files: int = 0) -> Any:
        form = await request.form(max_files=max_files, max_fields=10_000)
        expected = request.session.get("csrf", "")
        if not expected or not secrets.compare_digest(str(form.get("csrf", "")).encode(), expected.encode()):
            raise HTTPException(403, "The form has expired. Reload the page and try again.")
        return form
