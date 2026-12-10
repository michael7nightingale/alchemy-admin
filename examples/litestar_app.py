"""Litestar + sync SQLAlchemy:  uvicorn examples.litestar_app:app --reload"""

from litestar import Litestar
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from alchemy_admin import Admin

from .shared import Base, CategoryView, ProductView, TagView, admin_options, seed

engine = create_engine("sqlite:///demo_sync.db")


def setup_database() -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        seed(session)


admin = Admin(engine, **admin_options())
admin.register(ProductView, CategoryView, TagView)
app = Litestar([admin.litestar_handler("/admin")], on_startup=[setup_database])
