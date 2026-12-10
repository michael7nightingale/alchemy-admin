"""Check an installed wheel: import, render a page, serve the bundled assets."""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from starlette.testclient import TestClient

import alchemy_admin


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


engine = create_engine("sqlite:///smoke.db")
Base.metadata.create_all(engine)
admin = alchemy_admin.Admin(engine, secret_key="s" * 32, allow_anonymous=True)
admin.auto_register(Base)
with TestClient(admin.app) as client:
    for path in (
        "/",
        "/items",
        "/items/new",
        "/static/admin.js",
        "/static/unfold/css/styles.css",
        "/static/vendor/chart.js",
        "/static/unfold/fonts/inter/Inter-Regular.woff2",
    ):
        status = client.get(path).status_code
        assert status == 200, f"{path}: {status}"
print("smoke ok", alchemy_admin.__version__)
