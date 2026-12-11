"""One code path for sync and async SQLAlchemy.

All database work is written as plain functions taking a sync ``Session``.
For async binds they run through ``AsyncSession.run_sync``, for sync binds in a
worker thread, so the event loop is never blocked.
"""

from collections.abc import Callable
from typing import Any

from anyio import to_thread
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker


class Database:
    def __init__(self, bind: Any):
        """``bind`` is an Engine, AsyncEngine, sessionmaker or async_sessionmaker."""
        if isinstance(bind, AsyncEngine):
            bind = async_sessionmaker(bind)
        elif isinstance(bind, Engine):
            bind = sessionmaker(bind)
        if isinstance(bind, async_sessionmaker):
            self.is_async = True
        elif isinstance(bind, sessionmaker):
            self.is_async = issubclass(bind.class_, AsyncSession)
        else:
            raise TypeError("bind must be an Engine, AsyncEngine or a session factory")
        self.factory: Any = bind

    async def run(self, fn: Callable[[Session], Any]) -> Any:
        """Run ``fn(session)`` in a transaction: commit on success, rollback on error."""
        if self.is_async:
            async with self.factory() as session:
                result = await session.run_sync(fn)
                await session.commit()
                return result

        def work() -> Any:
            with self.factory() as session:
                result = fn(session)
                session.commit()
                return result

        return await to_thread.run_sync(work)
