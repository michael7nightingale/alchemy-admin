"""The typed configuration API."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from alchemy_admin import Admin, FormField, ListColumn, ModelView, Section, Tab
from examples.shared import Base, Category, Product, ProductView, Tag

from .test_admin import PRODUCT, env, login  # noqa: F401 - fixture


def test_references_and_typos():
    assert ProductView.model is Product
    view = ProductView()
    assert view.ordering == ["-created_at"] and view.search_fields[-1] == "category.name"
    assert view.list_display[:2] == ["name", "category"] and "availability" in view.list_display
    assert view.inlines[0].relation == "variants" and "variants" not in view.form_fields

    class Typo(ModelView[Product]):
        list_display = ["nmae"]

    with pytest.raises(ValueError, match="Did you mean 'name'"):
        Typo()

    class Foreign(ModelView[Product]):
        list_display = [Category.name]

    with pytest.raises(ValueError, match="belongs to another model"):
        Foreign()

    class Mixed(ModelView[Product]):
        layout = [Tab("a", [Product.name]), Section("b", [Product.price])]

    with pytest.raises(ValueError, match="tabs"):
        Mixed()


def test_auto_register_and_defaults():
    from sqlalchemy import create_engine

    engine = create_engine("sqlite://")
    admin = Admin(engine, secret_key="k", allow_anonymous=True)
    admin.register(ProductView)
    added = admin.auto_register(Base, category="Data")
    assert {v.model for v in added} >= {Category, Tag} and all(v.category == "Data" for v in added)
    assert Product not in {v.model for v in added}


def test_widgets_validators_and_filters(env):  # noqa: F811
    client, engine = env
    token = login(client)
    new = client.get("/admin/products/new").text
    assert all(x in new for x in ('type="range"', 'type="radio"', "aa-tags", "aa-affix", 'placeholder="AB-123"'))
    assert 'data-slug-from="name"' in client.get("/admin/categories/new").text

    data = {"csrf": token, **PRODUCT, "sku": "bad", "keywords": "red\nblue\n", "rating": "75"}
    r = client.post("/admin/products/new", data=data)
    assert r.status_code == 400 and "format: AB-123" in r.text
    client.post("/admin/products/new", data={**data, "sku": "ZZ-1"})
    with Session(engine) as s:
        chair = s.scalar(select(Product).where(Product.sku == "ZZ-1"))
        assert chair.keywords == ["red", "blue"] and chair.rating == 75

    def names(query):
        return [r["name"] for r in client.get(f"/admin/products/export?format=json&{query}").json()]

    assert "Chair" in names("f_created_at_preset=7d") and "Chair" in names("f_description__empty=empty")
    assert names("f_description__empty=filled") == [] and "Chair" not in names("f_rating=50")
    page = client.get("/admin/products?f_status=ACTIVE&f_price_from=1&f_created_at_preset=today").text
    assert "data-chips" in page and "Today" in page and "1 – …" in page
    listing = client.get("/admin/products?q=ZZ-1").text
    assert "aa-cell-progress" in listing and "sold out" not in listing.split("<tbody")[1]


def test_list_column_formats():
    class Formatted(ModelView[Product]):
        list_display = [
            ListColumn(Product.price, format="{:.1f}", prefix="~"),
            ListColumn(Product.name, sortable=False),
        ]
        fields_config = [FormField(Product.name, label="Title", required=False)]

    view = Formatted()
    view.admin = Admin.__new__(Admin)
    view.admin.strings = {}
    from decimal import Decimal

    assert view.cell(Product(price=Decimal("2.25"), name="x"), "price")["text"] == "~2.2"
    assert view.sortable == {"price"} and view.column_label("name") == "Title"
