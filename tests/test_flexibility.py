"""Unusual schemas and application setups."""

import io
import re
import uuid
from datetime import timedelta

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Interval, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from alchemy_admin import Admin, AuthBackend, ModelView, S3Storage, Widget


class Base(DeclarativeBase):
    pass


class Country(Base):
    __tablename__ = "countries"
    code: Mapped[str] = mapped_column(String(2), primary_key=True)
    region: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str]


class City(Base):
    __tablename__ = "cities"
    __table_args__ = (ForeignKeyConstraint(["code", "region"], ["countries.code", "countries.region"]),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str]
    code: Mapped[str | None]
    region: Mapped[str | None]
    country: Mapped[Country | None] = relationship()
    timeout: Mapped[timedelta | None] = mapped_column(Interval)


class Staff(Base):
    __tablename__ = "staff"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    role: Mapped[str] = mapped_column(default="user")
    reason: Mapped[str]
    password_hash: Mapped[str]
    color: Mapped[str | None]
    boss_id: Mapped[int | None] = mapped_column(ForeignKey("staff.id"))
    boss: Mapped["Staff | None"] = relationship(remote_side=[id])


class Upper(Widget):
    input_type = "color"

    def parse(self, raw):
        return raw.upper() or None


class CountryView(ModelView):
    model = Country
    name_plural = "Countries"


class CityView(ModelView):
    model = City
    name_plural = "Cities"
    list_filter = ["country"]


class StaffView(ModelView):
    model = Staff
    name_plural = "Staff"
    slug = "staff"
    password_fields = {"password_hash": lambda raw: "hashed:" + raw}
    widgets = {"color": Upper()}
    conditional_fields = {"reason": ("role", "admin")}

    def has_permission(self, request, permission):
        return request.state.admin_user == "root" or permission == "view"


class HeaderAuth(AuthBackend):
    login_url = "https://sso.example.test/login"

    async def current_user(self, request):
        return request.headers.get("x-user")


def make(tmp_path, **options):
    engine = create_engine(f"sqlite:///{tmp_path / 'a.db'}")
    Base.metadata.create_all(engine)
    admin = Admin(engine, secret_key="k", **options)
    admin.register(CountryView, CityView, StaffView)
    return engine, admin


def token(client, url):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(url).text).group(1)


def test_composite_uuid_sso_widgets_passwords(tmp_path):
    engine, admin = make(tmp_path, auth_backend=HeaderAuth())
    with TestClient(admin.app, headers={"x-user": "root"}) as client:
        csrf = token(client, "/countries/new")
        client.post("/countries/new", data={"csrf": csrf, "code": "de", "region": "eu", "name": "Germany"})
        options = client.get("/cities/options/country?q=Germ").json()
        key = options[0]["id"]
        assert key == '["de", "eu"]'
        r = client.post("/cities/new", data={"csrf": csrf, "name": "Berlin", "country": key, "timeout": "1 02:03:04"})
        assert r.status_code == 200
        with Session(engine) as s:
            city = s.scalar(select(City))
            assert city.country.name == "Germany" and city.timeout == timedelta(days=1, seconds=7384)
        assert "Berlin" in client.get("/cities", params={"f_country": key}).text
        assert client.get(f"/cities/edit?id={city.id}").status_code == 200

        staff = {"csrf": csrf, "name": "Ann", "role": "user", "reason": "", "password_hash": "s3cret", "color": "#abc"}
        assert client.post("/staff/new", data=staff).status_code == 200
        with Session(engine) as s:
            ann = s.scalar(select(Staff))
            assert (ann.password_hash, ann.color, ann.reason) == ("hashed:s3cret", "#ABC", "")
        edit = client.get(f"/staff/edit?id={ann.id}").text
        assert "hashed:" not in edit and 'type="color"' in edit
        client.post(f"/staff/edit?id={ann.id}", data={**staff, "password_hash": "", "name": "Anna"})
        with Session(engine) as s:
            assert s.get(Staff, ann.id).password_hash == "hashed:s3cret"
        # The conditional field is required only while it is shown.
        r = client.post("/staff/new", data={**staff, "role": "admin"})
        assert r.status_code == 400 and "required" in r.text

    with TestClient(admin.app, headers={"x-user": "guest"}) as client:
        assert client.get("/staff").status_code == 200
        assert client.get("/staff/new").status_code == 403
    with TestClient(admin.app) as client:
        r = client.get("/staff", follow_redirects=False)
        assert r.headers["location"].startswith("https://sso.example.test/login?next=")


def test_pages_templates_and_menu(tmp_path):
    (tmp_path / "report.html").write_text(
        '{% extends "base.html" %}{% block content %}Report: {{ total }}{% endblock %}'
    )
    (tmp_path / "dashboard.html").write_text(
        '{% extends "alchemy_admin/dashboard.html" %}{% block before %}Custom banner{% endblock %}'
    )
    _engine, admin = make(
        tmp_path,
        allow_anonymous=True,
        templates_dir=tmp_path,
        environment=("Staging", "yellow"),
        translations={"Dashboard": "Home"},
    )
    admin.add_page("reports/sales", "Sales report", lambda request: {"total": 42}, template="report.html")
    admin.add_page("raw", "Raw", lambda request: PlainTextResponse("ok"), template="report.html")
    admin.add_link("Docs", "https://docs.example.test")
    with TestClient(admin.app) as client:
        home = client.get("/").text
        assert all(x in home for x in ("Custom banner", "Sales report", "docs.example.test", "Staging", "Home"))
        assert "Report: 42" in client.get("/pages/reports/sales").text
        assert client.get("/pages/raw").text == "ok"
        assert client.get("/pages/none").status_code == 404


def test_separate_database_and_sqlmodel(tmp_path):
    from sqlmodel import Field as SQLField
    from sqlmodel import SQLModel

    class Hero(SQLModel, table=True):
        id: int | None = SQLField(default=None, primary_key=True)
        name: str
        power: int = 0

    other = create_engine(f"sqlite:///{tmp_path / 'other.db'}")
    SQLModel.metadata.create_all(other)

    class HeroView(ModelView):
        model = Hero
        bind = other

    _engine, admin = make(tmp_path, allow_anonymous=True)
    admin.register(HeroView)
    with TestClient(admin.app) as client:
        csrf = token(client, "/heros/new")
        client.post("/heros/new", data={"csrf": csrf, "name": "Deadpond", "power": "5"})
        with Session(other) as s:
            assert s.scalar(select(Hero)).power == 5
        assert "Deadpond" in client.get("/heros").text and client.get("/").status_code == 200


def test_s3_storage():
    class Client:
        files: dict = {}

        def upload_fileobj(self, file, bucket, key, ExtraArgs):
            self.files[key] = file.read()

        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://s3.test/{Params['Key']}"

        def delete_object(self, Bucket, Key):
            self.files.pop(Key)

    class Upload:
        filename, size, file = "a.png", 3, io.BytesIO(b"png")

    storage = S3Storage("bucket", prefix="up/", client=Client())
    name = storage.save(Upload())
    assert Client.files == {"up/" + name: b"png"} and storage.url(name).endswith(name)
    storage.delete(name)
    assert not Client.files
