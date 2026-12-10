"""Authentication. Use a password callable, or subclass AuthBackend to reuse your app's users."""

import inspect
import secrets
from collections.abc import Callable
from typing import Any

from anyio import to_thread
from starlette.requests import Request


async def call(fn: Callable, *args: Any) -> Any:
    """Run a sync or async callable without blocking the event loop."""
    if inspect.iscoroutinefunction(fn) or inspect.iscoroutinefunction(getattr(fn, "__call__", None)):  # noqa: B004
        return await fn(*args)
    return await to_thread.run_sync(fn, *args)


class AuthBackend:
    """Override to plug in your own authentication.

    * Built-in login page: implement ``authenticate``; the returned string is kept in
      the session and ``current_user`` turns it into your user object.
    * Single sign-on: set ``login_url`` and override ``current_user`` to read your
      cookie or header.
    """

    login_url: str | None = None  # external login page; None uses the built-in form

    async def authenticate(self, request: Request, username: str, password: str) -> str | None:
        return None

    async def current_user(self, request: Request) -> Any:
        return request.session.get("user")


class PasswordAuth(AuthBackend):
    """Wraps ``(username, password) -> bool | str``, sync or async."""

    def __init__(self, check: Callable, load_user: Callable | None = None):
        self.check = check
        self.load_user = load_user

    async def current_user(self, request: Request) -> Any:
        identity = request.session.get("user")
        if identity is None or self.load_user is None:
            return identity
        return await call(self.load_user, identity)  # None signs the user out

    async def authenticate(self, request: Request, username: str, password: str) -> str | None:
        result = await call(self.check, username, password)
        if not result:
            return None
        return result if isinstance(result, str) else username


class AnonymousAuth(AuthBackend):
    async def current_user(self, request: Request) -> Any:
        return ""


class SimpleAuth:
    """A single username/password pair, compared in constant time."""

    def __init__(self, username: str, password: str):
        if not password:
            raise ValueError("password must not be empty")
        self.username, self.password = username, password

    def __call__(self, username: str, password: str) -> bool:
        ok_user = secrets.compare_digest(username.encode(), self.username.encode())
        ok_pass = secrets.compare_digest(password.encode(), self.password.encode())
        return ok_user and ok_pass
