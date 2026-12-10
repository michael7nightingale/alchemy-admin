"""Rate limiting, revocable sessions, request limits, conflicts, hidden relations, orphaned files."""

import asyncio
import os
import re

import pytest
from sqlalchemy import ForeignKey, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship
from starlette.testclient import TestClient

from alchemy_admin import (
    Admin,
    FileStorage,
    MemoryRateLimiter,
    MemorySessionStore,
    ModelView,
    RedisRateLimiter,
    RedisSessionStore,
)

REDIS = os.environ.get("ADMIN_TEST_REDIS")


class Base(DeclarativeBase):
    pass


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    secret: Mapped[bool] = mapped_column(default=False)


class Member(Base):
    __tablename__ = "members"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    note: Mapped[str] = mapped_column(default="")
    photo: Mapped[str | None]
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    team: Mapped[Team | None] = relationship()


class TeamView(ModelView[Team]):
    def get_query(self, request):
        return select(Team).where(Team.secret.is_(False))


def csrf(client, url="/login"):
    return re.search(r'name="csrf" value="([^"]+)"', client.get(url).text).group(1)


def sign_in(client, username="me", password="pw"):
    return client.post("/login", data={"csrf": csrf(client), "username": username, "password": password})


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as s, s.begin():
        s.add_all([Team(id=1, name="Open"), Team(id=2, name="Hidden", secret=True),
                   Member(id=1, name="Ann", team_id=2)])
    return engine


def build(engine, tmp_path, **options):
    storage = FileStorage(tmp_path / "files", delete_orphaned=True)

    class MemberView(ModelView[Member]):
        list_display = [Member.name, Member.team]
        search_fields = [Member.name, "team.name"]
        file_fields = {Member.photo: storage}

    admin = Admin(engine, secret_key="x" * 32, authenticate=lambda u, p: p == "pw", **options)
    admin.register(MemberView, TeamView)
    return admin, storage


def test_rate_limit_is_per_account_with_a_wider_address_limit(engine, tmp_path):
    admin, _ = build(engine, tmp_path, max_login_attempts=2)
    with TestClient(admin.app) as client:
        codes = [sign_in(client, "victim", "no").status_code for _ in range(3)]
        assert codes == [401, 401, 429]
        assert sign_in(client, "other").status_code == 200  # others are not locked out
    spraying = MemoryRateLimiter()
    assert asyncio.run(spraying.hit("a", 1)) and not asyncio.run(spraying.hit("a", 1))
    small = MemoryRateLimiter(max_keys=3)
    for i in range(10):
        asyncio.run(small.hit(str(i), 5))
    assert len(small._hits) <= 3


def test_sessions_can_be_revoked(engine, tmp_path):
    admin, _ = build(engine, tmp_path, session_store=MemorySessionStore())
    with TestClient(admin.app) as client:
        sign_in(client)
        assert client.get("/members").status_code == 200
        stolen = dict(client.cookies)
        asyncio.run(admin.revoke("me"))
        assert client.get("/members", follow_redirects=False).status_code == 303
        sign_in(client)
        client.post("/logout", data={"csrf": csrf(client, "/members/new")})
        client.cookies.update(stolen)
        assert client.get("/members", follow_redirects=False).status_code == 303


def test_removed_user_is_signed_out(engine, tmp_path):
    users = {"me": "Me"}
    admin, _ = build(engine, tmp_path, load_user=users.get)
    with TestClient(admin.app) as client:
        sign_in(client)
        assert client.get("/members").status_code == 200
        users.clear()
        assert client.get("/members", follow_redirects=False).status_code == 303


def test_request_size_limit(engine, tmp_path):
    admin, _ = build(engine, tmp_path, max_request_size=2000)
    with TestClient(admin.app) as client:
        sign_in(client)
        token = csrf(client, "/members/new")
        r = client.post("/members/new", data={"csrf": token, "name": "x"},
                        files={"photo": ("a.png", b"0" * 5000)})
        assert r.status_code == 413
        chunks = iter([b"name=" + b"x" * 5000])
        r = client.post("/members/new", content=chunks,
                        headers={"content-type": "application/x-www-form-urlencoded"})
        assert r.status_code == 413


def test_conflicting_edit_of_one_field_is_reported(engine, tmp_path):
    admin, _ = build(engine, tmp_path)
    with TestClient(admin.app) as client:
        sign_in(client)
        page = client.get("/members/edit?id=1").text
        tokens = dict(re.findall(r'name="(_was-[^"]+)" value="([^"]+)"', page))
        form = {"csrf": csrf(client, "/members/new"), "name": "Mine", "note": "", **tokens}
        with Session(engine) as s, s.begin():
            s.get(Member, 1).name = "Theirs"
        r = client.post("/members/edit?id=1", data=form)
        assert r.status_code == 400 and "now: Theirs" in r.text
        with Session(engine) as s:
            assert s.get(Member, 1).name == "Theirs"
        # Saving the re-rendered form is a deliberate overwrite.
        again = dict(re.findall(r'name="(_was-[^"]+)" value="([^"]+)"', r.text))
        assert client.post("/members/edit?id=1", data={**form, **again}).status_code == 200
        with Session(engine) as s:
            assert s.get(Member, 1).name == "Mine"


def test_hidden_related_records_stay_hidden_and_untouched(engine, tmp_path):
    admin, _ = build(engine, tmp_path)
    with TestClient(admin.app) as client:
        sign_in(client)
        for url in ("/members", "/members/edit?id=1", "/members/export", "/members/options/team"):
            assert "Hidden" not in client.get(url).text, url
        assert "Ann" not in client.get("/members?q=Hidden").text.split("<main", 1)[-1].split("</table>")[0]
        page = client.get("/members/edit?id=1").text
        tokens = dict(re.findall(r'name="(_was-[^"]+)" value="([^"]+)"', page))
        client.post("/members/edit?id=1",
                    data={"csrf": csrf(client, "/members/new"), "name": "Ann B", "note": "", **tokens})
        with Session(engine) as s:
            member = s.get(Member, 1)
            assert (member.name, member.team_id) == ("Ann B", 2)


def test_replaced_and_deleted_files_are_removed(engine, tmp_path):
    admin, storage = build(engine, tmp_path)
    with TestClient(admin.app) as client:
        sign_in(client)
        token = csrf(client, "/members/new")
        client.post("/members/new", data={"csrf": token, "name": "P", "note": ""},
                    files={"photo": ("a.png", b"one")})
        files = lambda: sorted(p.read_bytes() for p in storage.directory.glob("*"))  # noqa: E731
        assert files() == [b"one"]
        client.post("/members/edit?id=2", data={"csrf": token, "name": "P", "note": ""},
                    files={"photo": ("b.png", b"two")})
        assert files() == [b"two"]
        client.post("/members/delete?id=2", data={"csrf": token})
        assert files() == []


def test_database_errors_do_not_leak(engine, tmp_path):
    admin, _ = build(engine, tmp_path)
    with TestClient(admin.app) as client:
        sign_in(client)
        r = client.post("/teams/new", data={"csrf": csrf(client, "/teams/new"), "name": "Open"})
        assert r.status_code == 400 and "UNIQUE" not in r.text and "may already exist" in r.text


@pytest.mark.skipif(not REDIS, reason="set ADMIN_TEST_REDIS=redis://... to test Redis")
def test_redis_backends():
    from redis.asyncio import Redis

    async def scenario():
        client = Redis.from_url(REDIS)
        await client.flushdb()
        limiter = RedisRateLimiter(client)
        assert await limiter.hit("a", 2) and await limiter.hit("a", 2) and not await limiter.hit("a", 2)
        await limiter.reset("a")
        assert await limiter.hit("a", 2)
        store = RedisSessionStore(client)
        first, second = await store.create("me", 60), await store.create("me", 60)
        assert await store.get(first) == "me"
        await store.delete(first)
        assert await store.get(first) is None and await store.get(second) == "me"
        await store.revoke("me")
        assert await store.get(second) is None
        await client.aclose()

    asyncio.run(scenario())
