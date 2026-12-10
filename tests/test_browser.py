"""The JavaScript, in a real browser. Skipped unless Playwright and Chrome/Chromium are available.

CI installs Chromium with ``playwright install chromium``; locally an installed Chrome works too.
"""

import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from alchemy_admin import Admin
from examples.shared import AdminLog, Base, Category, CategoryView, Product, ProductView, TagView, dashboard, seed

from .test_scale import Base as NestedBase
from .test_scale import Order, OrderView, ShopView

sync_api = pytest.importorskip("playwright.sync_api")


def serve(app):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline, "server did not start"
        time.sleep(0.02)
    return server, thread, f"http://127.0.0.1:{port}"


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        for options in ({}, {"channel": "chrome"}):
            try:
                instance = playwright.chromium.launch(**options)
                break
            except sync_api.Error:
                continue
        else:
            pytest.skip("no Chrome or Chromium")
        yield instance
        instance.close()


@pytest.fixture
def site(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'b.db'}")
    Base.metadata.create_all(engine)
    NestedBase.metadata.create_all(engine)
    with Session(engine) as s, s.begin():
        seed(s)
        s.add(Order(id=1, code="O1"))
    monkeypatch.setattr(ProductView.file_fields[Product.image], "directory", tmp_path / "files")
    admin = Admin(engine, secret_key="x" * 32, allow_anonymous=True, dashboard=dashboard, audit_model=AdminLog)
    admin.register(ProductView, CategoryView, TagView, OrderView, ShopView)
    app = FastAPI()
    admin.mount(app)
    server, thread, url = serve(app)
    yield url + "/admin", engine
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def page(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.set_default_timeout(8000)
    problems: list[str] = []
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("dialog", lambda dialog: dialog.accept("My view" if dialog.type == "prompt" else None))
    yield page
    context.close()
    assert not problems, problems  # script errors and Content-Security-Policy violations


def test_form_widgets_and_nested_rows(site, page):
    url, engine = site
    page.goto(f"{url}/categories/new")
    page.fill("[name=name]", "Новые Товары")
    assert page.input_value("[name=slug]") == "novye-tovary"

    page.goto(f"{url}/products/new")
    page.fill("[name=name]", "Lamp")
    page.locator("[data-name=category] input[type=search]").click()
    page.locator("[data-name=category] .menu-list button", has_text="Books").click()
    page.fill(".aa-tags input", "eco")
    page.press(".aa-tags input", "Enter")
    page.click("[data-tab='1']")
    page.fill("[name=price]", "12")
    page.click("[data-tab='2']")
    page.click("[data-add-row]")
    page.fill("[name^=inline-variants-][name$=-size]", "XL")
    page.click("button[name=_continue]")
    page.wait_for_selector("[role=status]")
    with Session(engine) as s:
        lamp = s.scalar(select(Product).where(Product.name == "Lamp"))
        assert (lamp.category.name, lamp.keywords, [v.size for v in lamp.variants]) == ("Books", ["eco"], ["XL"])

    page.goto(f"{url}/orders/edit?id=1")
    page.click("section.inline >> [data-add-row]")
    page.fill("[name$=-product]", "Desk")
    page.locator("section.inline section.inline [data-add-row]").click()
    page.fill("[name$=-text]", "fragile")
    page.click("button[name=_continue]")
    page.wait_for_selector("[role=status]")
    with Session(engine) as s:
        assert [(x.product, [n.text for n in x.notes]) for x in s.get(Order, 1).lines] == [("Desk", ["fragile"])]


def test_list_tools(site, page):
    url, _engine = site
    page.goto(f"{url}/products")
    page.fill("[name=edit-0-price]", "42.50")
    page.get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Saved rows: 1")

    page.locator("button[name=run][value^='duplicate|']").first.click()
    page.wait_for_selector("text=Duplicated.")

    page.get_by_text("Columns").click()
    page.locator("[data-column=category]").uncheck()
    page.reload()
    assert page.locator("th[data-col=category]").is_hidden()

    page.goto(f"{url}/products?f_status=ACTIVE")
    page.get_by_text("Saved views").click()
    page.click("[data-save-view]")
    page.goto(f"{url}/products")
    page.get_by_text("Saved views").click()
    page.get_by_role("link", name="My view").click()
    assert page.url.endswith("f_status=ACTIVE")

    page.goto(f"{url}/products")
    page.locator("input.action-select").first.check()
    page.select_option("select[name=action]", "edit_selected")
    page.get_by_role("button", name="Apply").click()
    page.check("[name=apply-status]")
    page.check("[name=bulk-status][value=ARCHIVED]")
    page.get_by_role("button", name="Apply").click()
    page.wait_for_selector("text=Saved rows: 1")


def test_reorder_palette_theme_and_unsaved_warning(site, page):
    url, engine = site
    page.goto(f"{url}/categories")
    handles = page.locator(".aa-handle")
    rows = page.locator("tbody[data-sortable]")
    handles.nth(3).drag_to(rows.nth(0), target_position={"x": 50, "y": 5})
    page.wait_for_selector("text=Order saved.")
    with Session(engine) as s:
        assert [c.id for c in s.scalars(select(Category).order_by(Category.position))] == [4, 1, 2, 3]

    page.keyboard.press("Control+k")
    page.keyboard.type("Product 07")
    page.locator("#palette a", has_text="Product 07").wait_for()
    page.keyboard.press("Enter")
    page.wait_for_url("**/products/edit?id=7")

    page.click("[data-popover=user-menu]")
    page.click("[data-theme=dark]")
    assert "dark" in page.locator("html").get_attribute("class")

    assert not page.evaluate("!window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")
    page.fill("[name=name]", "changed")
    assert page.evaluate("!window.dispatchEvent(new Event('beforeunload', {cancelable: true}))")
    page.goto(f"{url}/")
    page.wait_for_selector("canvas")
