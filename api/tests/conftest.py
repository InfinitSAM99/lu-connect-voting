"""
Pytest fixtures for LU-CONNECT-VOTING.

Isolation model: clean slate before every test.

Instead of wrapping each test in an outer transaction and rolling it
back (which conflicts with route handlers that use `with db.begin():`),
we TRUNCATE every application table at the start of every test. This
mirrors how the routes are actually written (they call `session.begin()`
themselves) and avoids SQLAlchemy's "a transaction is already begun"
error.

Concurrency model: TestClient runs the ASGI app in a worker thread.
SQLAlchemy sessions are not thread-safe, so the session the test uses
for setup is DIFFERENT from the session the route uses. Therefore:

- Test setup writes MUST call db_session.commit() before making the
  HTTP request, so the route's session sees the data.
- The `client` fixture overrides get_db to open a FRESH session per
  request from the same engine, so commits made by the route are
  visible to assertions that use a fresh query.

Safety: hard-fails if TEST_DATABASE_URL is missing or equals
DATABASE_URL. Migrations run once per session against the test DB.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings


_APP_TABLES = [
    "admin_sessions",
    "admin_invitation_codes",
    "university_members",
    "candidates",
    "election_positions",
    "elections",
    "universities",
    "rate_limit_hits",
]


def _assert_test_db_is_safe() -> None:
    if not settings.TEST_DATABASE_URL:
        pytest.exit("TEST_DATABASE_URL is not set. Refusing to run tests.")
    if settings.TEST_DATABASE_URL == settings.DATABASE_URL:
        pytest.exit(
            "TEST_DATABASE_URL equals DATABASE_URL. "
            "Refusing to run tests against production."
        )


# ======================================================================
# Session-scoped: engine + migrations
# ======================================================================

@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    _assert_test_db_is_safe()
    engine = create_engine(settings.TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def apply_migrations_once(test_engine: Engine) -> Iterator[None]:
    api_dir = Path(__file__).resolve().parent.parent
    cfg = Config(str(api_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_dir / "migrations"))

    original_url = settings.DATABASE_URL
    try:
        settings.DATABASE_URL = settings.TEST_DATABASE_URL
        command.upgrade(cfg, "head")
    finally:
        settings.DATABASE_URL = original_url
    yield


# ======================================================================
# Per-test: clean slate + session
# ======================================================================

@pytest.fixture()
def db_session(test_engine: Engine) -> Iterator[Session]:
    """
    Clean the app tables, then yield a session on the test engine.

    The TRUNCATE happens in its own transaction that commits before
    the session opens. The session is used by the test for setup and
    assertions. Test setup writes must call db_session.commit() for
    the route's session to see them.
    """
    with test_engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE TABLE "
            + ", ".join(_APP_TABLES)
            + " RESTART IDENTITY CASCADE"
        ))

    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


# ======================================================================
# Email mock
# ======================================================================

class ResendRecorder:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(
        self, *, to_email: str, display_code: str, is_founding_admin: bool
    ):
        from app.services.email_service import EmailResult
        self.calls.append({
            "to_email": to_email,
            "display_code": display_code,
            "is_founding_admin": is_founding_admin,
        })
        return EmailResult(delivered=True, mode="dev_log")


@pytest.fixture()
def mock_resend() -> Iterator[ResendRecorder]:
    recorder = ResendRecorder()
    with patch(
        "app.services.auth_service.send_admin_one_time_code",
        side_effect=recorder,
    ):
        yield recorder


# ======================================================================
# Data helpers
# ======================================================================

@pytest.fixture()
def make_university(db_session: Session):
    def _make(slug_prefix: str = "test") -> uuid.UUID:
        uid = uuid.uuid4()
        db_session.execute(
            text(
                "INSERT INTO universities (id, name, slug, country) "
                "VALUES (:id, :name, :slug, 'KE')"
            ),
            {
                "id": uid,
                "name": f"Test University {slug_prefix}",
                "slug": f"{slug_prefix}-{uid.hex[:8]}",
            },
        )
        db_session.commit()
        return uid
    return _make


@pytest.fixture()
def make_founding_admin(db_session: Session, make_university):
    def _make(email: str | None = None) -> tuple[uuid.UUID, uuid.UUID]:
        uni_id = make_university("uni")
        member_id = uuid.uuid4()
        email = email or f"founding-{member_id.hex[:8]}@example.org"
        db_session.execute(
            text(
                "INSERT INTO university_members "
                "(id, university_id, email, full_name, role, status, "
                " is_founding_admin) "
                "VALUES (:id, :u, :e, 'Founding Admin', 'admin', 'active', true)"
            ),
            {"id": member_id, "u": uni_id, "e": email},
        )
        db_session.commit()
        return uni_id, member_id
    return _make

# ======================================================================
# TestClient fixture
#
# Opens a fresh session per request so the route and the test do not
# share a session object (which would cause "transaction already
# begun" errors under FastAPI 0.165).
# ======================================================================

@pytest.fixture()
def client(test_engine):
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker
    from app.api import database as db_module
    from app.main import app

    factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    def _override_get_db():
        s = factory()
        if os.getenv("LU_TEST_AS_APP_ROLE", "").lower() == "true":
            s.info["as_app"] = True
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[db_module.get_db] = _override_get_db
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def id_hash_secret(monkeypatch):
    monkeypatch.setattr(settings, "LU_ID_HASH_SECRET", "test-only-" + "x" * 40)


@pytest.fixture(autouse=True)
def _rate_limit_off_by_default(monkeypatch):
    monkeypatch.setenv("LU_RATE_LIMIT_ENABLED", "false")


@pytest.fixture(autouse=True)
def login_notice(monkeypatch):
    """Never send real login notices from tests."""
    from unittest.mock import MagicMock
    mock = MagicMock()
    monkeypatch.setattr("app.api.routes.student_auth.send_new_login_notice", mock)
    return mock
