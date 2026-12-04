"""
Edge cases found by the coverage report: security checks in deps,
revoked/non-student token use, service-level guards, non-UTF-8 CSV,
and the real (mocked-at-Resend) email code paths.
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.session_helper import add_test_session
from app.core import security
from app.core.config import settings
from app.models.membership import UniversityMember
from app.models.student_auth import StudentAuthToken
from app.services import student_auth_service
from app.services.email_service import (
    EmailDeliveryError,
    send_admin_one_time_code,
    send_student_magic_link,
)


def _make_student(db_session, uni_id, status="active"):
    student = UniversityMember(
        id=uuid.uuid4(),
        university_id=uni_id,
        email=f"s-{uuid.uuid4().hex[:8]}@example.org",
        full_name="Test Student",
        role="student",
        status=status,
        is_founding_admin=False,
        admission_number=f"A-{uuid.uuid4().hex[:6]}",
        course="Math",
    )
    db_session.add(student)
    db_session.commit()
    add_test_session(db_session, student)
    return student


def _add_login_token(db_session, member_id):
    from app.services.student_auth_service import _new_token
    token_id, plaintext, hashed = _new_token()
    db_session.add(StudentAuthToken(
        id=token_id,
        member_id=member_id,
        token_hash=hashed,
        purpose="login",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
    ))
    db_session.commit()
    return plaintext


def _bearer(member_id, university_id, role="student"):
    token = security.sign_access_token(
        member_id=str(member_id),
        university_id=str(university_id),
        role=role,
        is_founding_admin=False,
        session_id=str(member_id),
    )
    return {"Authorization": f"Bearer {token}"}


# ======================================================================
# deps: token checks
# ======================================================================

class TestTokenChecks:
    @pytest.mark.parametrize("header", ["Token abc", "Bearer", "Bearer a b"])
    def test_malformed_authorization_header_is_401(self, client: TestClient, header):
        r = client.get("/students/me", headers={"Authorization": header})
        assert r.status_code == 401

    def test_valid_token_for_nonexistent_member_is_401(self, client: TestClient):
        r = client.get("/students/me", headers=_bearer(uuid.uuid4(), uuid.uuid4()))
        assert r.status_code == 401

    def test_university_mismatch_between_token_and_db_is_401(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_a, _a = make_founding_admin()
        uni_b, _b = make_founding_admin()
        student = _make_student(db_session, uni_a)
        # Correct member, but the token claims the OTHER university.
        r = client.get("/students/me", headers=_bearer(student.id, uni_b))
        assert r.status_code == 401
        # Sanity: the same member with the right university works.
        ok = client.get("/students/me", headers=_bearer(student.id, uni_a))
        assert ok.status_code == 200


# ======================================================================
# Login-token consumption by the wrong kind of member
# ======================================================================

class TestTokenUseByWrongMember:
    def test_revoked_student_cannot_use_unused_login_token(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _a = make_founding_admin()
        student = _make_student(db_session, uni_id, "active")
        token = _add_login_token(db_session, student.id)

        student.status = "revoked"
        db_session.commit()

        r = client.post("/auth/student/activate", json={"token": token})
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_token"

        db_session.expire_all()
        row = db_session.execute(
            select(StudentAuthToken).where(StudentAuthToken.member_id == student.id)
        ).scalar_one()
        assert row.consumed_at is None

    def test_admin_cannot_use_student_token_endpoint(
        self, client: TestClient, db_session, make_founding_admin
    ):
        _uni, admin_id = make_founding_admin()
        token = _add_login_token(db_session, admin_id)
        r = client.post("/auth/student/activate", json={"token": token})
        assert r.status_code == 401


# ======================================================================
# Service-level guards (independent of any route filtering)
# ======================================================================

class TestTokenIssueGuards:
    @pytest.mark.parametrize("status", ["pending", "revoked"])
    def test_issue_login_token_refuses_non_active(
        self, db_session, make_founding_admin, status
    ):
        uni_id, _a = make_founding_admin()
        student = _make_student(db_session, uni_id, status)
        with pytest.raises(student_auth_service.StudentAuthError):
            student_auth_service.issue_login_token(db_session, member_id=student.id)
        db_session.rollback()

    def test_issue_login_token_allows_active(self, db_session, make_founding_admin):
        uni_id, _a = make_founding_admin()
        student = _make_student(db_session, uni_id, "active")
        assert student_auth_service.issue_login_token(
            db_session, member_id=student.id
        )
        db_session.rollback()

    @pytest.mark.parametrize("status", ["active", "revoked"])
    def test_issue_activation_token_refuses_non_pending(
        self, db_session, make_founding_admin, status
    ):
        uni_id, _a = make_founding_admin()
        student = _make_student(db_session, uni_id, status)
        with pytest.raises(student_auth_service.StudentAuthError):
            student_auth_service.issue_activation_token(
                db_session, member_id=student.id
            )
        db_session.rollback()


# ======================================================================
# CSV that is not UTF-8
# ======================================================================

class TestNonUtf8Csv:
    def test_non_utf8_file_is_400(
        self, client: TestClient, db_session, make_founding_admin
    ):
        _uni, admin_id = make_founding_admin()
        member = db_session.get(UniversityMember, admin_id)
        headers = _bearer(member.id, member.university_id, role="admin")
        r = client.post(
            "/students/import",
            files={"file": ("s.csv", b"\xff\xfe\x00bad", "text/csv")},
            headers=headers,
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "invalid_csv"
        assert "UTF-8" in r.json()["detail"]["message"]


# ======================================================================
# Real email code paths (Resend itself mocked, our code runs)
# ======================================================================

@pytest.fixture()
def resend_on(monkeypatch):
    monkeypatch.setattr(settings, "LU_RESEND_API_KEY", "re_test_key")
    monkeypatch.setattr("resend.api_key", None, raising=False)
    with patch(
        "app.services.email_service.resend.Emails.send",
        return_value={"id": "em_1"},
    ) as send:
        yield send


class TestStudentEmail:
    def test_link_built_from_base_url(self, resend_on, monkeypatch, caplog):
        caplog.set_level(logging.DEBUG)
        monkeypatch.setattr(
            settings, "LU_STUDENT_LINK_BASE_URL", "https://vote.example.org/go"
        )
        res = send_student_magic_link(
            to_email="a@example.org", token="lu_activate_TOK", purpose="activation"
        )
        assert res.mode == "resend"
        params = resend_on.call_args.args[0]
        link = "https://vote.example.org/go?token=lu_activate_TOK"
        assert params["to"] == ["a@example.org"]
        assert link in params["text"]
        assert f"href='{link}'" in params["html"]
        assert "7 days" in params["text"]
        assert "lu_activate_TOK" not in caplog.text

    def test_base_url_with_query_uses_ampersand(self, resend_on, monkeypatch):
        monkeypatch.setattr(
            settings, "LU_STUDENT_LINK_BASE_URL", "https://x.org/go?lang=en"
        )
        send_student_magic_link(
            to_email="a@example.org", token="TOK", purpose="login"
        )
        params = resend_on.call_args.args[0]
        assert "https://x.org/go?lang=en&token=TOK" in params["text"]
        assert "30 minutes" in params["text"]

    def test_no_base_url_shows_raw_token(self, resend_on, monkeypatch):
        monkeypatch.setattr(settings, "LU_STUDENT_LINK_BASE_URL", "")
        send_student_magic_link(
            to_email="a@example.org", token="TOK123", purpose="login"
        )
        params = resend_on.call_args.args[0]
        assert "Your one-time token is: TOK123" in params["text"]

    def test_resend_failure_raises_and_does_not_log_token(
        self, resend_on, monkeypatch, caplog
    ):
        caplog.set_level(logging.DEBUG)
        monkeypatch.setattr(settings, "LU_STUDENT_LINK_BASE_URL", "")
        resend_on.side_effect = RuntimeError("provider down")
        with pytest.raises(EmailDeliveryError):
            send_student_magic_link(
                to_email="a@example.org", token="SECRETTOK", purpose="login"
            )
        assert "SECRETTOK" not in caplog.text


class TestAdminEmail:
    def test_founding_admin_email(self, resend_on, caplog):
        caplog.set_level(logging.DEBUG)
        res = send_admin_one_time_code(
            to_email="f@example.org",
            display_code="LU-ABCD-1234",
            is_founding_admin=True,
        )
        assert res.mode == "resend"
        params = resend_on.call_args.args[0]
        assert "LU-ABCD-1234" in params["subject"]
        assert "30 minutes" in params["text"]
        assert "LU-ABCD-1234" not in caplog.text

    def test_sub_admin_email(self, resend_on):
        send_admin_one_time_code(
            to_email="s@example.org",
            display_code="LU-WXYZ-9876",
            is_founding_admin=False,
        )
        params = resend_on.call_args.args[0]
        assert "10 minutes" in params["text"]

    def test_resend_failure_raises(self, resend_on):
        resend_on.side_effect = RuntimeError("provider down")
        with pytest.raises(EmailDeliveryError):
            send_admin_one_time_code(
                to_email="s@example.org",
                display_code="LU-WXYZ-9876",
                is_founding_admin=False,
            )
