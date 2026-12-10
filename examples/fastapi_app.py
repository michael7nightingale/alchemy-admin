"""FastAPI + async SQLAlchemy:  uvicorn examples.fastapi_app:app --reload"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from alchemy_admin import Admin

from .shared import Base, CategoryView, ProductView, TagView, admin_options, seed

engine = create_async_engine("sqlite+aiosqlite:///demo_async.db")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine).begin() as session:
        await session.run_sync(seed)
    yield
    await engine.dispose()


app = FastAPI(lifespan=lifespan)
admin = Admin(engine, **admin_options())
admin.register(ProductView, CategoryView, TagView)
admin.mount(app, "/admin")
