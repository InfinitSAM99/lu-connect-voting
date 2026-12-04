"""POST /students/{member_id}/resend-activation"""
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.models.membership import UniversityMember
from app.services import student_auth_service
from app.services.email_service import EmailDeliveryError, EmailResult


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
        "app.api.routes.students.send_student_magic_link",
        side_effect=recorder,
    ):
        yield recorder


def _bearer(member_id, university_id, role):
    token = security.sign_access_token(
        member_id=str(member_id),
        university_id=str(university_id),
        role=role,
        is_founding_admin=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _make_student(db_session, uni_id, status="pending"):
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
    return student


def _resend(client, headers, member_id):
    return client.post(f"/students/{member_id}/resend-activation", headers=headers)


class TestResendActivation:
    def test_pending_student_gets_new_activation_email(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, admin_id = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = _resend(client, _bearer(admin_id, uni_id, "admin"), student.id)
        assert r.status_code == 200
        body = r.json()
        assert body["member_id"] == str(student.id)
        assert body["email"] == student.email
        assert body["delivery_mode"] == "dev_log"
        assert len(mock_magic_link.calls) == 1
        assert mock_magic_link.calls[0]["purpose"] == "activation"
        assert mock_magic_link.calls[0]["to_email"] == student.email

    def test_new_token_works_and_old_token_is_dead(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, admin_id = make_founding_admin()
        student = _make_student(db_session, uni_id)
        old_token = student_auth_service.issue_activation_token(
            db_session, member_id=student.id
        )
        db_session.commit()

        r = _resend(client, _bearer(admin_id, uni_id, "admin"), student.id)
        assert r.status_code == 200
        new_token = mock_magic_link.calls[0]["token"]
        assert new_token != old_token

        assert client.post(
            "/auth/student/activate", json={"token": old_token}
        ).status_code == 401
        act = client.post("/auth/student/activate", json={"token": new_token})
        assert act.status_code == 200
        assert act.json()["member"]["status"] == "active"

    def test_other_university_student_is_404(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_a, admin_a = make_founding_admin()
        uni_b, _admin_b = make_founding_admin()
        student_b = _make_student(db_session, uni_b)
        r = _resend(client, _bearer(admin_a, uni_a, "admin"), student_b.id)
        assert r.status_code == 404
        assert mock_magic_link.calls == []

    def test_unknown_member_is_404(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, admin_id = make_founding_admin()
        r = _resend(client, _bearer(admin_id, uni_id, "admin"), uuid.uuid4())
        assert r.status_code == 404
        assert r.json()["detail"]["error"] == "not_found"

    def test_non_student_member_is_404(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, admin_id = make_founding_admin()
        r = _resend(client, _bearer(admin_id, uni_id, "admin"), admin_id)
        assert r.status_code == 404
        assert mock_magic_link.calls == []

    @pytest.mark.parametrize("status", ["active", "revoked"])
    def test_non_pending_student_is_409(
        self, client: TestClient, db_session, make_founding_admin,
        mock_magic_link, status
    ):
        uni_id, admin_id = make_founding_admin()
        student = _make_student(db_session, uni_id, status)
        r = _resend(client, _bearer(admin_id, uni_id, "admin"), student.id)
        assert r.status_code == 409
        assert r.json()["detail"]["error"] == "not_pending"
        assert mock_magic_link.calls == []

    def test_student_caller_is_401(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _admin = make_founding_admin()
        caller = _make_student(db_session, uni_id, "active")
        target = _make_student(db_session, uni_id, "pending")
        r = _resend(client, _bearer(caller.id, uni_id, "student"), target.id)
        assert r.status_code == 401
        assert mock_magic_link.calls == []

    def test_no_auth_is_401(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.post(f"/students/{student.id}/resend-activation")
        assert r.status_code == 401

    def test_email_failure_is_502(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        uni_id, admin_id = make_founding_admin()
        student = _make_student(db_session, uni_id)
        mock_magic_link.error = EmailDeliveryError("boom")
        r = _resend(client, _bearer(admin_id, uni_id, "admin"), student.id)
        assert r.status_code == 502
        assert r.json()["detail"]["error"] == "email_failed"
