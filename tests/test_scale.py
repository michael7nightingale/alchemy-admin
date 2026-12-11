"""Nested inlines, bulk edit, eager loading, tables without counting."""

import re

import pytest
from sqlalchemy import ForeignKey, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from starlette.testclient import TestClient

from alchemy_admin import Admin, Inline, ModelView
from alchemy_admin.views import pluralize


class Base(DeclarativeBase):
    pass


class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str]
    priority: Mapped[int] = mapped_column(default=0)
    shop_id: Mapped[int | None] = mapped_column(ForeignKey("shops.id"))
    shop: Mapped[Shop | None] = relationship()
    lines: Mapped[list["Line"]] = relationship(cascade="all, delete-orphan")


class Line(Base):
    __tablename__ = "lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product: Mapped[str]
    notes: Mapped[list["Note"]] = relationship(cascade="all, delete-orphan")


class Note(Base):
    __tablename__ = "line_notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("lines.id"))
    text: Mapped[str]


class NoteInline(Inline[Note]):
    relation = Line.notes


class LineInline(Inline[Line]):
    relation = Order.lines
    inlines = [NoteInline]


class OrderView(ModelView[Order]):
    list_display = [Order.code, Order.shop, Order.priority]
    bulk_edit_fields = [Order.priority, Order.shop]
    inlines = [LineInline]
    per_page = 5


class ShopView(ModelView[Shop]):
    show_total = False
    per_page = 5


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'n.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as s, s.begin():
        shops = [Shop(name=f"Shop {i}") for i in range(7)]
        s.add_all(shops)
        s.add_all([Order(code=f"O{i}", shop=shops[i % 7]) for i in range(7)])
    admin = Admin(engine, secret_key="x" * 32, allow_anonymous=True)
    admin.register(OrderView, ShopView)
    with TestClient(admin.app) as client:
        token = re.search(r'name="csrf" value="([^"]+)"', client.get("/orders/new").text).group(1)
        yield client, engine, token


def tree(engine, order_id=1):
    with Session(engine) as s:
        return [(line.product, [n.text for n in line.notes]) for line in s.get(Order, order_id).lines]


def test_nested_inlines(env):
    client, engine, token = env
    new = client.get("/orders/edit?id=1").text
    assert "inline-lines-__i1__-inline-notes-__i2__-text" in new

    prefix = "inline-lines-0-"
    note = prefix + "inline-notes-0-"
    base = {"csrf": token, "code": "O0", "priority": "0"}
    created = {**base, prefix + "_id": "", prefix + "product": "Lamp", note + "_id": "", note + "text": "fragile"}
    r = client.post("/orders/edit?id=1", data=created)
    assert r.status_code == 200, re.findall(r"(?:text-red-600 text-xs|bg-red-100)[^>]*>([^<]+)<", r.text)
    assert tree(engine) == [("Lamp", ["fragile"])]
    with Session(engine) as s:
        line_id = s.scalar(select(Line.id))
        note_id = s.scalar(select(Note.id))

    bad = client.post(
        "/orders/edit?id=1",
        data={
            **base,
            prefix + "_id": str(line_id),
            prefix + "product": "Lamp",
            note + "_id": str(note_id),
            note + "text": "",
        },
    )
    assert bad.status_code in (200, 400)
    edit = {
        **base,
        prefix + "_id": str(line_id),
        prefix + "product": "Desk",
        note + "_id": str(note_id),
        note + "text": "heavy",
        prefix + "inline-notes-1-_id": "",
        prefix + "inline-notes-1-text": "blue",
    }
    client.post("/orders/edit?id=1", data=edit)
    assert tree(engine) == [("Desk", ["heavy", "blue"])]
    client.post("/orders/edit?id=1", data={**base, prefix + "_id": str(line_id), prefix + "_delete": "1"})
    assert tree(engine) == []
    with Session(engine) as s:
        assert s.scalar(select(Note)) is None


def test_bulk_edit(env):
    client, engine, token = env
    post = lambda **data: client.post(
        "/orders/action", data={"csrf": token, "action": "edit_selected", "id": ["1", "2"], **data}
    )
    assert 'name="apply-priority"' in post().text
    assert post(_confirmed="1").status_code == 400
    assert post(_confirmed="1", **{"apply-priority": "1", "bulk-priority": "x"}).status_code == 400
    assert (
        "Saved rows: 2" in post(_confirmed="1", **{"apply-priority": "1", "bulk-priority": "5", "bulk-shop": "3"}).text
    )
    with Session(engine) as s:
        orders = s.scalars(select(Order).order_by(Order.id)).all()
        assert [o.priority for o in orders[:3]] == [5, 5, 0] and [o.shop_id for o in orders[:2]] == [1, 2]


def test_relations_are_loaded_in_bulk_and_count_can_be_skipped(env):
    client, engine, _ = env
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    client.get("/orders")
    assert sum("FROM shops" in s for s in statements) == 1, statements
    statements.clear()
    first, second = client.get("/shops").text, client.get("/shops?page=2").text
    assert not any("count(" in s.lower() for s in statements)
    assert "?page=2" in first and "Shop 6" in second and "?page=3" not in second


def test_plurals():
    assert pluralize("Settings") == "Settings" and pluralize("Auction Defaults") == "Auction Defaults"
    assert [pluralize(w) for w in ("User", "Status", "Category", "Day", "Box")] == [
        "Users",
        "Statuses",
        "Categories",
        "Days",
        "Boxes",
    ]
