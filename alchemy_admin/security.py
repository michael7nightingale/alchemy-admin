"""Login rate limiting, revocable sessions and a request size limit."""

import secrets
import time
from typing import Any

from starlette.exceptions import HTTPException


class RateLimiter:
    """Counts login attempts. Implement ``hit`` and ``reset`` to share state between workers."""

    async def hit(self, key: str, limit: int) -> bool:
        """Register an attempt; False when ``key`` is over ``limit`` within the window."""
        raise NotImplementedError

    async def reset(self, key: str) -> None:
        raise NotImplementedError


class MemoryRateLimiter(RateLimiter):
    """Per process. Use ``RedisRateLimiter`` with more than one worker."""

    def __init__(self, window: int = 300, max_keys: int = 10_000):
        self.window, self.max_keys = window, max_keys
        self._hits: dict[str, list[float]] = {}

    async def hit(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        if len(self._hits) >= self.max_keys:
            self._hits = {k: v for k, v in self._hits.items() if v[-1] > now - self.window}
            while len(self._hits) >= self.max_keys:
                del self._hits[next(iter(self._hits))]
        recent = [t for t in self._hits.get(key, []) if t > now - self.window]
        if len(recent) >= limit:
            self._hits[key] = recent
            return False
        self._hits[key] = [*recent, now]
        return True

    async def reset(self, key: str) -> None:
        self._hits.pop(key, None)


class RedisRateLimiter(RateLimiter):
    """``client`` is a ``redis.asyncio.Redis``."""

    def __init__(self, client: Any, window: int = 300, prefix: str = "alchemy_admin:login:"):
        self.client, self.window, self.prefix = client, window, prefix

    async def hit(self, key: str, limit: int) -> bool:
        name = self.prefix + key
        count = await self.client.incr(name)
        if count == 1:
            await self.client.expire(name, self.window)
        return count <= limit

    async def reset(self, key: str) -> None:
        await self.client.delete(self.prefix + key)


class SessionStore:
    """Server-side record of who is signed in, so that sessions can be revoked."""

    async def create(self, identity: str, max_age: int) -> str:
        raise NotImplementedError

    async def get(self, session_id: str) -> str | None:
        raise NotImplementedError

    async def delete(self, session_id: str) -> None:
        raise NotImplementedError

    async def revoke(self, identity: str) -> None:
        """Sign the user out everywhere."""
        raise NotImplementedError


class MemorySessionStore(SessionStore):
    """Per process and lost on restart: for a single worker."""

    def __init__(self) -> None:
        self._sessions: dict[str, tuple[str, float]] = {}

    async def create(self, identity: str, max_age: int) -> str:
        now = time.monotonic()
        self._sessions = {k: v for k, v in self._sessions.items() if v[1] > now}
        session_id = secrets.token_urlsafe(32)
        self._sessions[session_id] = (identity, now + max_age)
        return session_id

    async def get(self, session_id: str) -> str | None:
        entry = self._sessions.get(session_id)
        return entry[0] if entry and entry[1] > time.monotonic() else None

    async def delete(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)

    async def revoke(self, identity: str) -> None:
        self._sessions = {k: v for k, v in self._sessions.items() if v[0] != identity}


class RedisSessionStore(SessionStore):
    """``client`` is a ``redis.asyncio.Redis``."""

    def __init__(self, client: Any, prefix: str = "alchemy_admin:session:"):
        self.client, self.prefix = client, prefix

    async def create(self, identity: str, max_age: int) -> str:
        session_id = secrets.token_urlsafe(32)
        await self.client.set(self.prefix + session_id, identity, ex=max_age)
        index = f"{self.prefix}user:{identity}"
        await self.client.sadd(index, session_id)
        await self.client.expire(index, max_age)
        return session_id

    async def get(self, session_id: str) -> str | None:
        value = await self.client.get(self.prefix + session_id)
        return value.decode() if isinstance(value, bytes) else value

    async def delete(self, session_id: str) -> None:
        await self.client.delete(self.prefix + session_id)

    async def revoke(self, identity: str) -> None:
        index = f"{self.prefix}user:{identity}"
        for session_id in await self.client.smembers(index):
            await self.delete(session_id.decode() if isinstance(session_id, bytes) else session_id)
        await self.client.delete(index)


class BodyLimit:
    """Reject request bodies over ``max_size`` bytes while they are being received."""

    def __init__(self, app: Any, max_size: int):
        self.app, self.max_size = app, max_size

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        received = 0

        async def limited() -> Any:
            nonlocal received
            if declared.isdigit() and int(declared) > self.max_size:
                raise HTTPException(413, "The request is too large")
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_size:
                raise HTTPException(413, "The request is too large")
            return message

        await self.app(scope, limited, send)
