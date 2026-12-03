"""Tests for POST /auth/student/login (request a new magic link)."""
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.models.membership import UniversityMember
from app.models.student_auth import StudentAuthToken
from app.services.email_service import EmailDeliveryError, EmailResult

GENERIC = "If that account exists, a login link has been sent to its email."


class MagicLinkRecorder:
    def __init__(self):
        self.calls = []
        self.error = None

    def __call__(self, *, to_email, token, purpose):
        if self.error:
            raise self.error
        self.calls.append({"to_email": to_email, "token": token, "purpose": purpose})
        return EmailResult(delivered=True, mode="dev_log")


@pytest.fixture()
def mock_magic_link():
    recorder = MagicLinkRecorder()
    with patch(
        "app.api.routes.student_auth.send_student_magic_link",
        side_effect=recorder,
    ):
        yield recorder


def _slug(db_session, uni_id):
    return db_session.execute(
        text("SELECT slug FROM universities WHERE id = :i"), {"i": uni_id}
    ).scalar_one()


def _make_student(db_session, uni_id, *, status="active", email="alice@example.org"):
    student = UniversityMember(
        id=uuid.uuid4(),
        university_id=uni_id,
        email=email,
        full_name="Alice",
        role="student",
        status=status,
        is_founding_admin=False,
        admission_number=f"A-{uuid.uuid4().hex[:6]}",
        course="Math",
    )
    db_session.add(student)
    db_session.commit()
    return student


def _token_count(db_session):
    db_session.expire_all()
    return db_session.execute(
        select(func.count()).select_from(StudentAuthToken)
    ).scalar_one()


def _login(client, email, slug):
    return client.post(
        "/auth/student/login", json={"email": email, "university_slug": slug}
    )


class TestStudentLogin:
    def test_active_student_gets_link_and_can_use_it(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        r = _login(client, "alice@example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert len(mock_magic_link.calls) == 1
        call = mock_magic_link.calls[0]
        assert call["to_email"] == "alice@example.org"
        assert call["purpose"] == "login"

        act = client.post("/auth/student/activate", json={"token": call["token"]})
        assert act.status_code == 200
        assert act.json()["member"]["email"] == "alice@example.org"

    def test_email_is_case_insensitive(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        r = _login(client, "ALICE@Example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert len(mock_magic_link.calls) == 1

    def test_unknown_email_same_response_no_email(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        r = _login(client, "nobody@example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert mock_magic_link.calls == []
        assert _token_count(db_session) == 0

    def test_pending_student_gets_nothing(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id, status="pending")
        r = _login(client, "alice@example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert mock_magic_link.calls == []
        assert _token_count(db_session) == 0

    def test_revoked_student_gets_nothing(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id, status="revoked")
        r = _login(client, "alice@example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert mock_magic_link.calls == []
        assert _token_count(db_session) == 0

    def test_wrong_university_slug_gets_nothing(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_a, _x = make_founding_admin()
        uni_b, _y = make_founding_admin()
        _make_student(db_session, uni_a)
        r = _login(client, "alice@example.org", _slug(db_session, uni_b))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert mock_magic_link.calls == []
        assert _token_count(db_session) == 0

    def test_cooldown_blocks_second_request(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        slug = _slug(db_session, uni_id)
        first = _login(client, "alice@example.org", slug)
        second = _login(client, "alice@example.org", slug)
        assert first.json() == second.json() == {"message": GENERIC}
        assert len(mock_magic_link.calls) == 1
        assert _token_count(db_session) == 1

    def test_new_link_after_cooldown_invalidates_old_one(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        slug = _slug(db_session, uni_id)

        _login(client, "alice@example.org", slug)
        old_token = mock_magic_link.calls[0]["token"]

        # Pretend the first link was requested two minutes ago.
        db_session.execute(text(
            "UPDATE student_auth_tokens "
            "SET created_at = now() - interval '2 minutes'"
        ))
        db_session.commit()

        _login(client, "alice@example.org", slug)
        assert len(mock_magic_link.calls) == 2
        new_token = mock_magic_link.calls[1]["token"]

        assert client.post(
            "/auth/student/activate", json={"token": old_token}
        ).status_code == 401
        assert client.post(
            "/auth/student/activate", json={"token": new_token}
        ).status_code == 200

    def test_email_failure_is_generic_and_discards_token(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _a = make_founding_admin()
        _make_student(db_session, uni_id)
        mock_magic_link.error = EmailDeliveryError("boom")
        r = _login(client, "alice@example.org", _slug(db_session, uni_id))
        assert r.status_code == 200
        assert r.json() == {"message": GENERIC}
        assert _token_count(db_session) == 0

    def test_invalid_email_is_422(self, client: TestClient, mock_magic_link):
        r = client.post(
            "/auth/student/login",
            json={"email": "not-an-email", "university_slug": "x"},
        )
        assert r.status_code == 422

    def test_missing_slug_is_422(self, client: TestClient, mock_magic_link):
        r = client.post("/auth/student/login", json={"email": "a@example.org"})
        assert r.status_code == 422
