"""End-to-end checks, run for both stacks: FastAPI+async and Litestar+sync."""

import os
import re

import pytest
from fastapi import FastAPI
from litestar import Litestar
from sqlalchemy import MetaData, create_engine, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from alchemy_admin import Admin, SimpleAuth
from examples.shared import (
    AdminLog,
    Base,
    CategoryView,
    Product,
    ProductView,
    Status,
    TagView,
    Variant,
    dashboard,
    seed,
)

# Run the same tests against real servers (the database is wiped), for example:
#   ADMIN_TEST_POSTGRES=postgresql+asyncpg://user:pass@localhost/test
#   ADMIN_TEST_MYSQL=mysql+aiomysql://user:pass@localhost/test
SERVERS = {"postgres": os.environ.get("ADMIN_TEST_POSTGRES"), "mysql": os.environ.get("ADMIN_TEST_MYSQL")}
SYNC_DRIVERS = {"+asyncpg": "+psycopg", "+aiomysql": "+pymysql"}
STACKS = ["fastapi-async", "litestar-sync"]
STACKS += [f"{name}-{mode}" for name, url in SERVERS.items() if url for mode in ("async", "sync")]


@pytest.fixture(params=STACKS)
def env(request, tmp_path):
    path = tmp_path / "test.db"
    server = SERVERS.get(request.param.partition("-")[0])
    if server:
        sync_url = server
        for async_driver, sync_driver in SYNC_DRIVERS.items():
            sync_url = sync_url.replace(async_driver, sync_driver)
        sync = create_engine(sync_url)
        leftovers = MetaData()  # other test modules share the server database
        leftovers.reflect(sync)
        leftovers.drop_all(sync)
    else:
        sync = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(sync)
    with Session(sync) as s, s.begin():
        seed(s)
    is_async = request.param.endswith("async")
    url = server or f"sqlite+aiosqlite:///{path}"
    bind = create_async_engine(url) if is_async else sync
    admin = Admin(
        bind, secret_key="test", authenticate=SimpleAuth("admin", "pw"), dashboard=dashboard, audit_model=AdminLog
    )
    admin.register(ProductView, CategoryView, TagView)
    if is_async:
        app = FastAPI()
        admin.mount(app)
    else:
        app = Litestar([admin.litestar_handler()])
    with TestClient(app) as client:
        yield client, sync
    sync.dispose()


def csrf(client, url):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(url).text).group(1)


def login(client):
    token = csrf(client, "/admin/login")
    r = client.post("/admin/login", data={"csrf": token, "username": "admin", "password": "pw"})
    assert r.status_code == 200 and "Dashboard" in r.text
    return csrf(client, "/admin/products/new")


def test_auth_and_csrf(env):
    client, _ = env
    for url in ("/admin/", "/admin/products", "/admin/products/export", "/admin/products/options/tags"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303 and "/admin/login" in r.headers["location"], url
    token = csrf(client, "/admin/login")
    bad = client.post("/admin/login", data={"csrf": token, "username": "admin", "password": "no"})
    assert bad.status_code == 401
    login(client)
    assert client.post("/admin/products/new", data={"name": "x"}).status_code == 403


def test_pages(env):
    client, _ = env
    login(client)
    assert "Products by category" in client.get("/admin/").text
    r = client.get("/admin/products?q=Product+07&sort=-price&f_in_stock=&f_category=1&page=99")
    assert r.status_code == 200
    assert "Product 07" in client.get("/admin/products?q=Product+07").text
    assert "Nothing found" in client.get("/admin/products?q=%25").text
    assert client.get("/admin/products?f_status=ACTIVE&f_created_at_from=2000-01-01").status_code == 200
    assert client.get("/admin/static/admin.css").status_code == 200
    export = client.get("/admin/products/export")
    assert export.text.count("\n") == 61
    options = client.get("/admin/products/options/category?q=Boo").json()
    assert [o["label"] for o in options] == ["Books"]
    assert client.get("/admin/products/edit?id=999").status_code == 404
    assert client.get("/admin/products/edit?id=abc").status_code == 404


def test_crud_and_actions(env):
    client, engine = env
    token = login(client)
    data = {
        "csrf": token,
        "name": "<b>Lamp</b>",
        "price": "-1",
        "status": "ACTIVE",
        "in_stock": ["0", "1"],
        "category": "2",
        "tags": ["1", "2"],
        "description": "",
    }
    r = client.post("/admin/products/new", data=data)
    assert r.status_code == 400 and "cannot be negative" in r.text

    r = client.post("/admin/products/new", data={**data, "price": "10.50", "_continue": "1"})
    assert r.status_code == 200 and "&lt;b&gt;Lamp" in r.text and "<b>Lamp" not in r.text
    with Session(engine) as s:
        lamp = s.scalar(select(Product).where(Product.name == "<b>Lamp</b>"))
        assert lamp.in_stock and lamp.category_id == 2 and {t.id for t in lamp.tags} == {1, 2}
        pid, created_at = lamp.id, lamp.created_at

    edit = {**data, "name": "Lamp", "price": "12", "in_stock": "0", "tags": ["3"]}
    assert client.post(f"/admin/products/edit?id={pid}", data=edit).status_code == 200
    with Session(engine) as s:
        lamp = s.get(Product, pid)
        assert (lamp.name, lamp.in_stock, [t.id for t in lamp.tags]) == ("Lamp", False, [3])
        assert lamp.created_at == created_at

    r = client.post("/admin/products/action", data={"csrf": token, "action": "archive", "id": [str(pid)]})
    assert "Archived: 1" in r.text
    with Session(engine) as s:
        assert s.get(Product, pid).status is Status.ARCHIVED

    # Deleting a category that still has products must fail cleanly.
    r = client.post("/admin/categories/delete?id=1", data={"csrf": token})
    assert "still depend" in r.text
    r = client.post(f"/admin/products/delete?id={pid}", data={"csrf": token})
    assert "Deleted: 1" in r.text
    with Session(engine) as s:
        assert s.get(Product, pid) is None


def test_requires_explicit_auth_choice():
    with pytest.raises(ValueError):
        Admin(create_engine("sqlite://"), secret_key="x")


PRODUCT = {"name": "Chair", "price": "5", "status": "ACTIVE", "in_stock": "1", "category": "1"}


def variant(index, row_id="", size="", stock="0", **extra):
    prefix = f"inline-variants-{index}-"
    return {
        prefix + "_id": row_id,
        prefix + "size": size,
        prefix + "stock": stock,
        **{prefix + k: v for k, v in extra.items()},
    }


def test_inlines(env):
    client, engine = env
    token = login(client)
    data = {"csrf": token, **PRODUCT, **variant(0, size="S", stock="3"), **variant(1)}
    r = client.post("/admin/products/new", data={**data, "_continue": "1"})
    assert r.status_code == 200 and 'value="S"' in r.text
    with Session(engine) as s:
        row = s.scalar(select(Variant))
        assert (row.size, row.stock) == ("S", 3)  # the blank second row was ignored
        pid, vid = row.product_id, row.id

    edit = f"/admin/products/edit?id={pid}"
    bad = client.post(edit, data={"csrf": token, **PRODUCT, **variant(0, str(vid), "M", "x")})
    assert bad.status_code == 400 and 'value="M"' in bad.text

    client.post(
        edit, data={"csrf": token, **PRODUCT, **variant(0, str(vid), "M", "4"), **variant(1, size="L", stock="1")}
    )
    with Session(engine) as s:
        assert [v.size for v in s.get(Product, pid).variants] == ["M", "L"]

    # A row belonging to another product cannot be edited through this one.
    other = client.post("/admin/products/edit?id=1", data={"csrf": token, **PRODUCT, **variant(0, str(vid), "HACK")})
    assert other.status_code == 400
    client.post(edit, data={"csrf": token, **PRODUCT, **variant(0, str(vid), "M", "4", _delete="1")})
    with Session(engine) as s:
        assert s.get(Variant, vid) is None


def test_files(env, tmp_path, monkeypatch):
    client, engine = env
    storage = ProductView.file_fields[Product.image]
    monkeypatch.setattr(storage, "directory", tmp_path / "uploads")
    token = login(client)
    data = {"csrf": token, **PRODUCT}

    r = client.post("/admin/products/new", data=data, files={"image": ("x.svg", b"<svg/>")})
    assert r.status_code == 400
    r = client.post("/admin/products/new", data={**data, "price": "-1"}, files={"image": ("a.png", b"png")})
    assert r.status_code == 400 and not list(storage.directory.glob("*")), "orphan left behind"

    client.post("/admin/products/new", data=data, files={"image": ("../../a.PNG", b"png")})
    with Session(engine) as s:
        product = s.scalar(select(Product).where(Product.name == "Chair"))
        pid, name = product.id, product.image
    assert (storage.directory / name).read_bytes() == b"png" and name.endswith(".png")
    assert client.get(f"/admin/products/file/image?id={pid}").content == b"png"
    client.post(f"/admin/products/edit?id={pid}", data={**data, "image__clear": "1"})
    with Session(engine) as s:
        assert s.get(Product, pid).image is None
    assert storage.path("../test.db") is None


def test_lockout_and_language(env):
    client, _ = env
    token = csrf(client, "/admin/login")
    form = {"csrf": token, "username": "admin", "password": "no"}
    codes = [client.post("/admin/login", data=form).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert client.post("/admin/login", data={**form, "password": "pw"}).status_code == 429


def test_russian_and_secret_columns():
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

    from alchemy_admin import ModelView

    class Local(DeclarativeBase):
        pass

    class User(Local):
        __tablename__ = "users"
        id: Mapped[int] = mapped_column(primary_key=True)
        email: Mapped[str]
        password_hash: Mapped[str]

    view = ModelView(User)
    assert view.list_display == ["id", "email"] and view.form_fields == ["email"]
    admin = Admin(create_engine("sqlite://"), secret_key="x", allow_anonymous=True, language="ru")
    admin.register(view)
    with TestClient(admin.app) as client:
        assert "Страница не найдена" in client.get("/missing").text


def test_async_dashboard_callback(tmp_path) -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'async_dash.db'}"
    async_engine = create_async_engine(db_url)

    async def async_dash(session, _request):
        val = await session.scalar(text("SELECT 42"))
        return {"stats": [("Answer", str(val))]}

    admin = Admin(async_engine, secret_key="x" * 32, allow_anonymous=True, dashboard=async_dash)
    with TestClient(admin.app) as client:
        res = client.get("/")
        assert res.status_code == 200
        assert "42" in res.text
