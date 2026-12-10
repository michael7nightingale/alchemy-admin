"""List features, actions, import, history and search, on both stacks."""

import json
import re
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from examples.shared import AdminLog, Category, Product, Status

from .test_admin import PRODUCT, env, login  # noqa: F401 - fixture


def count(engine, model=Product):
    with Session(engine) as s:
        return s.scalar(select(func.count()).select_from(model))


def test_actions(env):  # noqa: F811
    client, engine = env
    token = login(client)
    post = lambda data: client.post("/admin/products/action", data={"csrf": token, **data})

    assert "Duplicated." in post({"run": "duplicate|1"}).text
    assert count(engine) == 61
    assert post({"run": "archive|1"}).status_code == 403  # a bulk action is not a row action
    assert post({"run": "delete_selected|1"}).status_code == 403

    assert 'name="data-percent"' in post({"action": "change_price", "id": "2"}).text
    bad = post({"action": "change_price", "id": "2", "_confirmed": "1", "data-percent": "x"})
    assert bad.status_code == 400
    with Session(engine) as s:
        before = s.get(Product, 2).price
    assert "Updated: 1" in post({"action": "change_price", "id": "2", "_confirmed": "1", "data-percent": "10"}).text
    with Session(engine) as s:
        assert s.get(Product, 2).price == (before * Decimal("1.1")).quantize(Decimal("0.01"))

    assert "Activated:" in post({"run": "activate_drafts|"}).text
    with Session(engine) as s:
        assert not s.scalar(select(func.count(Product.id)).where(Product.status == Status.DRAFT, Product.id < 61))


def test_list_editable_filters_and_reorder(env):  # noqa: F811
    client, engine = env
    token = login(client)
    data = {
        "csrf": token,
        "edit-0-_id": "1",
        "edit-0-price": "77.70",
        "edit-0-in_stock": "0",
        "edit-1-_id": "2",
        "edit-1-price": "oops",
        "edit-1-in_stock": "1",
    }
    assert "Enter a number." in client.post("/admin/products/bulk-update", data=data).text
    with Session(engine) as s:
        assert s.get(Product, 1).price != Decimal("77.70")  # all or nothing
    assert (
        "Saved rows: 1"
        in client.post(
            "/admin/products/bulk-update", data={"csrf": token, "edit-0-_id": "1", "edit-0-price": "77.70"}
        ).text
    )
    with Session(engine) as s:
        assert s.get(Product, 1).price == Decimal("77.70")

    def total(query):
        return client.get(f"/admin/products/export?format=json&{query}").json()

    assert len(total("f_status=ACTIVE&f_status=DRAFT")) == len(total("f_status=ACTIVE")) + len(total("f_status=DRAFT"))
    assert [r["name"] for r in total("f_price_from=77.70&f_price_to=77.70")] == ["Product 01"]
    assert len(total("f_category=1&f_category=2")) == len(total("f_category=1")) + len(total("f_category=2"))
    assert len(total("tab=1")) == len(total("f_status=ACTIVE"))
    assert client.get("/admin/products?f_category=1&f_status=ACTIVE&tab=2").status_code == 200

    client.post("/admin/categories/reorder", data={"csrf": token, "page": "1", "id": ["3", "1", "4", "2"]})
    with Session(engine) as s:
        assert [c.id for c in s.scalars(select(Category).order_by(Category.position))] == [3, 1, 4, 2]


def test_import_export(env):  # noqa: F811
    client, engine = env
    token = login(client)

    def upload(text):
        return client.post(
            "/admin/products/import", data={"csrf": token}, files={"file": ("p.csv", text.encode(), "text/csv")}
        )

    exported = client.get("/admin/products/export?q=Product+0").text
    assert "Imported: 0 new, 9 updated." in upload(exported).text  # round trip
    csv_text = "id,Name,Price,Category,Status,Tags\n1,Renamed,3,Books,active,new; sale\n,Fresh,4,2,DRAFT,\n"
    assert "Imported: 1 new, 1 updated." in upload(csv_text).text
    with Session(engine) as s:
        one = s.get(Product, 1)
        assert (one.name, one.category.name, sorted(t.name for t in one.tags)) == ("Renamed", "Books", ["new", "sale"])
    total = count(engine)
    r = upload("Name,Price,Category\nOk,1,Books\nBroken,abc,Books\n")
    assert r.status_code == 400 and "Line 3" in r.text and count(engine) == total
    assert upload("Name\nNo price\n").status_code == 400 and count(engine) == total


def test_history_richtext_and_search(env):  # noqa: F811
    client, engine = env
    token = login(client)
    dirty = '<div onclick="x()"><strong>Hi</strong><script>alert(1)</script><a href="javascript:x">l</a></div>'
    client.post("/admin/products/new", data={"csrf": token, **PRODUCT, "description": dirty})
    with Session(engine) as s:
        chair = s.scalar(select(Product).where(Product.name == "Chair"))
        pid = chair.id
        assert chair.description == "<div><strong>Hi</strong><a>l</a></div>"
    client.post(f"/admin/products/edit?id={pid}", data={"csrf": token, **PRODUCT, "name": "Stool"})
    client.post(f"/admin/products/delete?id={pid}", data={"csrf": token})
    with Session(engine) as s:
        log = list(s.scalars(select(AdminLog).order_by(AdminLog.id)))
        assert [e.action for e in log] == ["create", "update", "delete"]
        assert log[1].changes["Name"] == ["Chair", "Stool"] and log[1].user == "admin"

    client.post("/admin/products/edit?id=1", data={"csrf": token, **PRODUCT, "name": "Seen"})
    assert "Seen" in client.get("/admin/products/history?id=1").text
    assert "Recent actions" in client.get("/admin/").text

    results = client.get("/admin/search?q=Seen").json()
    assert results and results[0]["title"] == "Seen" and results[0]["url"].endswith("edit?id=1")
    client.cookies.clear()
    assert client.get("/admin/search?q=Seen", follow_redirects=False).status_code == 303
    assert json.dumps(results)


def test_button_attributes_are_real_attributes(env):  # noqa: F811
    client, _ = env
    login(client)
    page = client.get("/admin/products?q=Product").text
    assert 'formaction="/admin/products/bulk-update?q=Product"' in page
    assert 'data-confirm="Activate every draft?"' in page
    assert "&#34;" not in page


def test_saving_does_not_undo_someone_elses_changes(env):  # noqa: F811
    client, engine = env
    token = login(client)

    def shown(url):
        return dict(re.findall(r'name="(_was-[^"]+)" value="([^"]+)"', client.get(url).text))

    with Session(engine) as s:
        one = s.get(Product, 1)
        mine = {
            "csrf": token,
            "name": "Mine",
            "price": str(one.price),
            "status": one.status.name,
            "category": str(one.category_id),
            "tags": [str(t.id) for t in one.tags],
        }
    was = shown("/admin/products/edit?id=1")
    listing = client.get("/admin/products?q=Product+02").text
    row = dict(re.findall(r'name="(_was-[^"]+)" value="([^"]+)"', listing))
    stale_price = re.search(r'name="edit-0-price"[^>]*value="([^"]+)"', listing).group(1)
    assert was and row
    with Session(engine) as s, s.begin():  # somebody else saves in the meantime
        s.get(Product, 1).price = Decimal("999")
        s.get(Product, 2).price = Decimal("888")
    client.post("/admin/products/edit?id=1", data={**mine, **was})
    client.post(
        "/admin/products/bulk-update",
        data={
            "csrf": token,
            "edit-0-_id": "2",
            "edit-0-in_stock": "0",
            "edit-0-price": stale_price,
            **row,
        },
    )
    with Session(engine) as s:
        assert (s.get(Product, 1).name, s.get(Product, 1).price) == ("Mine", Decimal("999"))
        assert s.get(Product, 2).price == Decimal("888")
