"""Row-level access, permissions, CSRF and output escaping on every route."""

import re

import pytest
from sqlalchemy import ForeignKey, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from starlette.testclient import TestClient

from alchemy_admin import Admin, AuditLogMixin, Inline, ModelView, action
from alchemy_admin.sanitize import sanitize_html


class Base(DeclarativeBase):
    pass


class Log(AuditLogMixin, Base):
    __tablename__ = "log"


class Doc(Base):
    __tablename__ = "docs"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]
    owner: Mapped[str]
    position: Mapped[int] = mapped_column(default=0)
    notes: Mapped[list["Note"]] = relationship(cascade="all, delete-orphan")


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("docs.id"))
    text: Mapped[str]


class NoteInline(Inline[Note]):
    relation = Doc.notes


class DocView(ModelView[Doc]):
    list_display = [Doc.title, Doc.owner]
    list_editable = [Doc.title]
    ordering_field = Doc.position
    form_fields = [Doc.title, Doc.owner]
    inlines = [NoteInline]
    can_import = True

    def get_query(self, request):
        return select(Doc).where(Doc.owner == "me")

    @action("Mark", location=("bulk", "row"))
    def mark(self, session, objects, request):
        for doc in objects:
            doc.title = "marked"
        return f"Marked: {len(objects)}"


class ReadOnlyView(DocView):
    slug = "readonly"
    can_create = can_edit = can_delete = can_export = can_import = False


class HiddenView(DocView):
    slug = "hidden"
    can_view = False


@pytest.fixture
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 's.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as s, s.begin():
        s.add_all(
            [
                Doc(id=1, title="mine", owner="me"),
                Doc(id=2, title="TOPSECRET", owner="other", position=7, notes=[Note(id=5, text="hush")]),
            ]
        )
    admin = Admin(engine, secret_key="k", authenticate=lambda u, p: p == "pw", audit_model=Log)
    admin.register(DocView, ReadOnlyView, HiddenView)
    with TestClient(admin.app) as client:
        token = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
        client.post("/login", data={"csrf": token, "username": "me", "password": "pw"})
        token = re.search(r'name="csrf" value="([^"]+)"', client.get("/docs/new").text).group(1)
        yield client, engine, token


def hidden(engine):
    with Session(engine) as s:
        doc = s.get(Doc, 2)
        return None if doc is None else (doc.title, doc.owner, doc.position, [n.text for n in doc.notes])


UNTOUCHED = ("TOPSECRET", "other", 7, ["hush"])


def test_hidden_rows_cannot_be_read(env):
    client, _, _ = env
    for url in ("/", "/docs", "/docs/export", "/docs/export?format=json", "/search?q=TOPSECRET", "/docs?q=TOP"):
        body = client.get(url).text
        assert "TOPSECRET</a>" not in body and '"TOPSECRET' not in body, url
    for url in ("/docs/edit?id=2", "/docs/delete?id=2", "/docs/history?id=2"):
        assert client.get(url).status_code == 404, url


def test_hidden_rows_cannot_be_changed(env):
    client, engine, token = env

    def post(url, **data):
        return client.post(url, data={"csrf": token, **data})

    assert post("/docs/edit?id=2", title="x", owner="me").status_code in (400, 404)
    post("/docs/delete?id=2")
    post("/docs/action", action="delete_selected", id="2")
    post("/docs/action", run="mark|2")
    post("/docs/bulk-update", **{"edit-0-_id": "2", "edit-0-title": "x"})
    post("/docs/reorder", page="1", id=["2", "1"])
    client.post(
        "/docs/import", data={"csrf": token}, files={"file": ("a.csv", b"id,Title,Owner\n2,x,me\n", "text/csv")}
    )
    # A row of someone else's document cannot be attached to mine.
    post("/docs/edit?id=1", title="mine", owner="me", **{"inline-notes-0-_id": "5", "inline-notes-0-text": "stolen"})
    assert hidden(engine) == UNTOUCHED


def test_permissions_on_every_route(env):
    client, engine, token = env
    for url in (
        "/readonly/new",
        "/readonly/delete?id=1",
        "/readonly/export",
        "/readonly/import",
        "/hidden",
        "/hidden/edit?id=1",
        "/hidden/export",
        "/hidden/history?id=1",
    ):
        assert client.get(url).status_code == 403, url
    for url, data in (
        ("/readonly/edit?id=1", {"title": "x"}),
        ("/readonly/delete?id=1", {}),
        ("/readonly/bulk-update", {"edit-0-_id": "1", "edit-0-title": "x"}),
        ("/readonly/reorder", {"id": "1"}),
        ("/readonly/action", {"run": "mark|1"}),
        ("/readonly/action", {"action": "delete_selected", "id": "1"}),
    ):
        assert client.post(url, data={"csrf": token, **data}).status_code == 403, url
    assert 'href="/hidden"' not in client.get("/").text
    with Session(engine) as s:
        assert s.get(Doc, 1).title == "mine"


def test_every_post_needs_csrf(env):
    client, _, _ = env
    for url in (
        "/login",
        "/logout",
        "/docs/new",
        "/docs/edit?id=1",
        "/docs/delete?id=1",
        "/docs/action",
        "/docs/bulk-update",
        "/docs/reorder",
        "/docs/import",
    ):
        assert client.post(url, data={"csrf": "wrong"}).status_code == 403, url


def test_escaping_headers_redirects_and_formulas(env):
    client, _, token = env
    payload = '"><script>alert(1)</script>'
    client.post("/docs/new", data={"csrf": token, "title": payload, "owner": "me"})
    client.post("/docs/new", data={"csrf": token, "title": "=1+1", "owner": "me"})
    for url in ("/docs", "/docs?q=script", "/", "/docs/edit?id=3", "/docs/history?id=3"):
        assert "<script>alert" not in client.get(url).text, url
    assert "'=1+1" in client.get("/docs/export").text
    response = client.get("/docs")
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert client.get("/static/..%2F..%2Fapp.py").status_code == 404

    client.cookies.clear()
    token = re.search(r'name="csrf" value="([^"]+)"', client.get("/login").text).group(1)
    r = client.post(
        "/login?next=//evil.example", follow_redirects=False, data={"csrf": token, "username": "me", "password": "pw"}
    )
    assert r.headers["location"] == "/"


@pytest.mark.parametrize(
    "dirty",
    [
        "<img src=x onerror=alert(1)>",
        "<svg><script>1</script></svg>",
        '<a href="JaVaScRiPt:alert(1)">x</a>',
        '<a href=" javascript:alert(1)">x</a>',
        '<a href="data:text/html,1">x</a>',
        '<p style="x" onclick="y">x</p>',
        "<iframe src=//evil></iframe>",
        "<<script>script>alert(1)<</script>/script>",
        "<math><mtext></mtext></math>",
    ],
)
def test_sanitizer(dirty):
    clean = sanitize_html(dirty).lower()
    assert not re.search(r"<(script|img|svg|iframe|math)|\son\w+=|javascript:|data:text|style=", clean), clean


def test_sanitizer_keeps_formatting_and_closes_tags():
    assert sanitize_html("<div><strong>a<br>b") == "<div><strong>a<br>b</strong></div>"
    assert sanitize_html('<a href="https://x.test/?a=1&b=2">l</a>').startswith('<a href="https://x.test/?a=1&amp;b=2"')
