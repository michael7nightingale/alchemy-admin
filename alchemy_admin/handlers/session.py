"""Login, logout and shared error handling."""

# View attributes are normalized to plain names at startup, which mypy cannot follow.
# mypy: disable-error-code="arg-type,call-arg,index,misc,operator,return-value,union-attr"

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from ..auth import call

logger = logging.getLogger("alchemy_admin")


class SessionHandlers:
    if TYPE_CHECKING:  # attributes come from the class this is mixed into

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
