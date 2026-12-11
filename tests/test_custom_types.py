"""``TypeDecorator`` columns, including the base classes of advanced-alchemy."""

import re
import uuid
from datetime import datetime, timezone

import pytest
from advanced_alchemy.base import UUIDAuditBase
from sqlalchemy import BINARY, ForeignKey, create_engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship
from sqlalchemy.types import TypeDecorator
from starlette.testclient import TestClient

from alchemy_admin import Admin


class BinaryUUID(TypeDecorator):
    """A UUID stored as bytes: the column type alone does not say it is a UUID."""

    impl = BINARY(16)
    cache_ok = True

    @property
    def python_type(self):
        return uuid.UUID

    def process_bind_param(self, value, dialect):
        return None if value is None else value.bytes

    def process_result_value(self, value, dialect):
        return None if value is None else uuid.UUID(bytes=value)


class Shelf(UUIDAuditBase):
    __tablename__ = "aa_shelves"
    name: Mapped[str]


class Volume(UUIDAuditBase):
    __tablename__ = "aa_volumes"
    title: Mapped[str]
    tag: Mapped[uuid.UUID | None] = mapped_column(BinaryUUID)
    shelf_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("aa_shelves.id"))
    shelf: Mapped[Shelf | None] = relationship()


@pytest.fixture
def site(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 't.db'}")
    Shelf.metadata.create_all(engine, tables=[Shelf.__table__, Volume.__table__])
    with Session(engine) as session, session.begin():
        session.add(Volume(title="One", tag=uuid.UUID(int=7), shelf=Shelf(name="Top")))
    admin = Admin(engine, secret_key="x" * 32, allow_anonymous=True)
    admin.auto_register(
        Shelf, exclude=tuple(m.class_ for m in Shelf.registry.mappers if m.class_ not in (Shelf, Volume))
    )
    with TestClient(admin.app) as client:
        yield client, engine


def test_records_open_save_and_filter(site):
    client, engine = site
    listing = client.get("/volumes").text
    link = re.search(r'href="(/volumes/edit\?id=[^"]+)"', listing).group(1)
    page = client.get(link)
    assert page.status_code == 200 and str(uuid.UUID(int=7)) in page.text
    with Session(engine) as session:
        before = session.scalar(select(Volume))
        shelf_id, created = str(before.shelf_id), before.created_at
    form = {
        "csrf": re.search(r'name="csrf" value="([^"]+)"', page.text).group(1),
        "title": "Two",
        "tag": str(uuid.UUID(int=9)),
        "shelf": shelf_id,
        "created_at": "2026-05-01T10:00:00",
        "updated_at": "2026-05-01T10:00:00",
    }
    assert client.post(link, data=form).status_code == 200
    with Session(engine) as session:
        volume = session.scalar(select(Volume))
        assert (volume.title, volume.tag) == ("Two", uuid.UUID(int=9))
        assert volume.created_at == datetime(2026, 5, 1, 10, tzinfo=timezone.utc) != created


def test_enum_primary_key(tmp_path):
    import enum

    from sqlalchemy.orm import DeclarativeBase

    class Local(DeclarativeBase):
        pass

    class Scheme(enum.Enum):
        ALLOWED = "allowed"

    class Defaults(Local):
        __tablename__ = "defaults"
        scheme: Mapped[Scheme] = mapped_column(primary_key=True)
        note: Mapped[str]

    engine = create_engine(f"sqlite:///{tmp_path / 'e.db'}")
    Local.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        session.add(Defaults(scheme=Scheme.ALLOWED, note="n"))
    admin = Admin(engine, secret_key="x" * 32, allow_anonymous=True)
    admin.auto_register(Local)
    with TestClient(admin.app) as client:
        link = re.search(r'href="(/defaults/edit\?id=[^"]+)"', client.get("/defaults").text).group(1)
        assert link.endswith("id=ALLOWED") and client.get(link).status_code == 200
