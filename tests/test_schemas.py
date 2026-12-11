"""Schemas the admin was not written for: auto_register them, then use every page of every model."""

import enum
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import (
    Computed,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    String,
    TypeDecorator,
    create_engine,
    func,
    select,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    column_property,
    mapped_column,
    relationship,
)
from starlette.testclient import TestClient

from alchemy_admin import Admin, ModelView


class Base(DeclarativeBase):
    pass


class Money(TypeDecorator):
    impl = Integer
    cache_ok = True


class Kind(str, enum.Enum):
    A = "a"
    B = "b"


class Person(Base):  # joined table inheritance
    __tablename__ = "people"
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(50))
    __mapper_args__ = {"polymorphic_on": "type", "polymorphic_identity": "person"}


class Engineer(Person):
    __tablename__ = "engineers"
    id: Mapped[int] = mapped_column(ForeignKey("people.id"), primary_key=True)
    language: Mapped[str] = mapped_column(String(20), default="py")
    __mapper_args__ = {"polymorphic_identity": "engineer"}


class Vehicle(Base):  # single table inheritance
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(20))
    __mapper_args__ = {"polymorphic_on": "type", "polymorphic_identity": "vehicle"}


class Truck(Vehicle):
    load: Mapped[int | None]
    __mapper_args__ = {"polymorphic_identity": "truck"}


class Category(Base):  # self-referential
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(50))
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"))
    parent: Mapped["Category | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["Category"]] = relationship(back_populates="parent")


class Enrollment(Base):  # association object with a composite key made of foreign keys
    __tablename__ = "enrollments"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), primary_key=True)
    course_code: Mapped[str] = mapped_column(ForeignKey("courses.code"), primary_key=True)
    grade: Mapped[int | None]
    student: Mapped["Student"] = relationship(back_populates="enrollments")
    course: Mapped["Course"] = relationship()


class Student(Base):
    __tablename__ = "students"
    id: Mapped[int] = mapped_column(primary_key=True)
    first: Mapped[str] = mapped_column(String(30))
    last: Mapped[str] = mapped_column(String(30))
    born: Mapped[date | None]
    enrollments: Mapped[list[Enrollment]] = relationship(back_populates="student")
    full_name: Mapped[str] = column_property(first + " " + last)

    @hybrid_property
    def initials(self) -> str:
        return self.first[:1] + self.last[:1]


class Course(Base):  # natural string primary key
    __tablename__ = "courses"
    code: Mapped[str] = mapped_column(String(10), primary_key=True)
    credits: Mapped[int] = mapped_column(default=3)


class Invoice(Base):
    __tablename__ = "invoices"
    year: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    cents: Mapped[int | None] = mapped_column(Money)
    double: Mapped[int | None] = mapped_column(Integer, Computed("number * 2"))
    kind: Mapped[Kind] = mapped_column(default=Kind.A)
    blob: Mapped[bytes | None] = mapped_column(LargeBinary)
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    notes: Mapped[str | None] = mapped_column(String(100), deferred=True)
    lines: Mapped[list["InvoiceLine"]] = relationship(lazy="raise", viewonly=True)


class InvoiceLine(Base):  # composite foreign key without a relationship back
    __tablename__ = "invoice_lines"
    __table_args__ = (ForeignKeyConstraint(["year", "number"], ["invoices.year", "invoices.number"]),)
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int]
    number: Mapped[int]


class Author(Base):
    __tablename__ = "authors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    books: Mapped[list["Book"]] = relationship(lazy="dynamic", foreign_keys="Book.author_id")
    drafts: Mapped[list["Draft"]] = relationship(lazy="write_only")


class Book(Base):
    __tablename__ = "books"
    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id"))
    editor_id: Mapped[int | None] = mapped_column(ForeignKey("authors.id"))
    editor: Mapped[Author | None] = relationship(foreign_keys=[editor_id], lazy="raise")


class Draft(Base):
    __tablename__ = "drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id"))


class Search(Base):  # its plural collides with a built-in admin route
    __tablename__ = "searches"
    id: Mapped[int] = mapped_column(primary_key=True)


class Searche(Base):
    __tablename__ = "other"
    id: Mapped[int] = mapped_column(primary_key=True)


class Page(Base):  # "pages" is a reserved route
    __tablename__ = "site_pages"
    id: Mapped[int] = mapped_column(primary_key=True)


def rows() -> list:
    ann = Student(first="Ann", last="Lee", born=date(2000, 1, 2))
    math = Course(code="m/1 a", credits=5)
    root = Category(title="root")
    return [
        Person(name="P"),
        Engineer(name="E"),
        Vehicle(),
        Truck(load=5),
        root,
        Category(title="leaf", parent=root),
        ann,
        math,
        Enrollment(student=ann, course=math, grade=4),
        Invoice(
            year=2026,
            number=7,
            amount=Decimal("9.50"),
            cents=950,
            blob=b"\x00",
            notes="n",
            created=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
        Author(name="A"),
        Book(author_id=1, editor_id=1),
        Draft(author_id=1),
    ]


SERVERS = [os.environ.get(name) for name in ("ADMIN_TEST_POSTGRES", "ADMIN_TEST_MYSQL")]


def sync_url(url: str) -> str:
    return url.replace("+asyncpg", "+psycopg").replace("+aiomysql", "+pymysql")


@pytest.fixture(params=["sqlite", *[u for u in SERVERS if u]], ids=lambda u: u.split("+")[0])
def site(request, tmp_path):
    url = f"sqlite:///{tmp_path / 's.db'}" if request.param == "sqlite" else sync_url(request.param)
    engine = create_engine(url)
    leftovers = MetaData()  # other test modules share the server database
    leftovers.reflect(engine)
    leftovers.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        for row in rows():
            session.add(row)
            session.flush()
    admin = Admin(engine, secret_key="x" * 32, allow_anonymous=True)
    admin.auto_register(Base)
    with TestClient(admin.app, raise_server_exceptions=False) as client:
        yield client, admin, engine
    engine.dispose()


def token(page: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def edit_links(page: str, slug: str) -> list[str]:
    return re.findall(rf'href="(/{slug}/edit\?id=[^"]+)"', page)


def form_data(page: str) -> dict:
    """What a browser would submit from the record form, unchanged."""
    form = page.split('id="record"', 1)[1].split("</form>", 1)[0]
    form = re.sub(r"<template>.*?</template>", "", form, flags=re.S)
    data: dict = {}
    for tag in re.findall(r"<input\b[^>]*>", form):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        if (
            re.search(r"\sdisabled[\s>]", tag)
            or "name" not in attrs
            or attrs.get("type") in ("file", "submit", "search")
        ):
            continue
        if attrs.get("type") in ("checkbox", "radio") and not re.search(r"\schecked[\s>]", tag):
            continue
        data.setdefault(attrs["name"], []).append(attrs.get("value", ""))
    for attrs, body in re.findall(r"<textarea\b([^>]*)>(.*?)</textarea>", form, re.S):
        if "disabled" not in attrs:
            data[re.search(r'name="([^"]+)"', attrs).group(1)] = body.removeprefix("\n")
    for attrs, body in re.findall(r"<select\b([^>]*)>(.*?)</select>", form, re.S):
        if "disabled" not in attrs:
            chosen = re.search(r'value="([^"]*)" selected', body) or re.search(r'value="([^"]*)"', body)
            data[re.search(r'name="([^"]+)"', attrs).group(1)] = chosen.group(1) if chosen else ""
    return {
        k: ([__import__("html").unescape(x) for x in v] if isinstance(v, list) else __import__("html").unescape(v))
        for k, v in data.items()
    }


def snapshot(engine) -> dict:
    with engine.connect() as connection:
        return {t.name: sorted(map(repr, connection.execute(select(t)).all())) for t in Base.metadata.sorted_tables}


def test_every_page_of_every_model(site):
    client, admin, engine = site
    assert len(admin.views) == len(list(Base.registry.mappers))
    assert client.get("/").status_code == 200
    problems = []

    def check(url: str, response) -> bool:
        if response.status_code != 200:
            problems.append(f"{response.status_code} {url}")
        return response.status_code == 200

    for slug, view in admin.views.items():
        listing = client.get(f"/{slug}")
        if not check(f"/{slug}", listing):
            continue
        sortable = sorted(view.sortable)
        queries = [f"?q=a&sort={name}" for name in sortable] + ["?q=1"]
        for url in [f"/{slug}{q}" for q in queries] + [
            f"/{slug}/export",
            f"/{slug}/export?format=json",
            f"/{slug}/new",
            "/search?q=an",
        ]:
            check(url, client.get(url))
        for name in view.form_fields:
            if view.fields[name].kind == "relation":
                check(f"/{slug}/options/{name}", client.get(f"/{slug}/options/{name}?q=a"))
        for link in edit_links(listing.text, slug)[:2]:
            link = link.replace("&amp;", "&")
            page = client.get(link)
            if not check(link, page):
                continue
            check(link + " delete", client.get(link.replace("/edit?", "/delete?")))
            # Saving an untouched form must change nothing.
            before = snapshot(engine)
            saved = client.post(link, data=form_data(page.text))
            if not check("save " + link, saved):
                errors = re.findall(r"(?:text-red-600 text-xs|bg-red-100)[^>]*>([^<]+)<", saved.text)
                problems.append(f"   {errors}")
            if snapshot(engine) != before:
                problems.append(f"untouched save changed data: {link}")
    assert not problems, "\n".join(problems)


def test_create_with_natural_and_composite_keys(site):
    client, _, engine = site
    csrf = token(client.get("/courses/new").text)
    client.post("/courses/new", data={"csrf": csrf, "code": "x&y?", "credits": "2"})
    client.post("/invoices/new", data={"csrf": csrf, "year": "2027", "number": "1", "amount": "3", "kind": "B"})
    r = client.post("/engineers/new", data={"csrf": csrf, "name": "New", "language": "go"})
    assert r.status_code == 200, re.findall(r"(?:text-red-600 text-xs|bg-red-100)[^>]*>([^<]+)<", r.text)
    client.post("/trucks/new", data={"csrf": csrf, "load": "9"})
    with Session(engine) as session:
        assert session.get(Course, "x&y?").credits == 2
        assert session.get(Invoice, (2027, 1)).double == 2
        engineer = session.scalar(select(Engineer).where(Engineer.language == "go"))
        assert engineer.type == "engineer"
        assert session.scalar(select(Truck).where(Truck.load == 9)).type == "truck"


def test_colliding_names_get_distinct_addresses(site):
    _, admin, _ = site
    assert {"pages-2", "searches", "searches-2"} <= set(admin.views)

    class Explicit(ModelView[Page]):
        slug = "login"

    with pytest.raises(ValueError, match="reserved"):
        admin.register(Explicit)
