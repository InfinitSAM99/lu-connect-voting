"""
M3 hardening tests: per-row savepoints in the CSV import, and
login-token handling on /auth/student/activate.
"""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import security
from app.models.membership import UniversityMember
from app.models.student_auth import StudentAuthToken
from app.services import student_import_service


def _csv(rows):
    header = "admission_number,full_name,email,course\n"
    return (header + "".join(",".join(r) + "\n" for r in rows)).encode("utf-8")


def _admin_headers(db_session, admin_id):
    member = db_session.get(UniversityMember, admin_id)
    token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )
    return {"Authorization": f"Bearer {token}"}


def _students(db_session, uni_id):
    db_session.expire_all()
    return db_session.execute(
        select(UniversityMember).where(
            UniversityMember.university_id == uni_id,
            UniversityMember.role == "student",
        )
    ).scalars().all()


def _make_student(db_session, uni_id, status):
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


# ======================================================================
# CSV import: one bad row must not discard good rows
# ======================================================================

class TestImportSavepoints:
    def test_case_variant_duplicate_email_keeps_other_rows(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        csv_data = _csv([
            ["S1", "Carol One", "carol@example.org", "Math"],
            ["S2", "Carol Two", "CAROL@example.org", "Math"],
            ["S3", "Dave", "dave@example.org", "Math"],
        ])
        r = client.post(
            "/students/import",
            files={"file": ("s.csv", csv_data, "text/csv")},
            headers=_admin_headers(db_session, admin_id),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["success_count"] == 2
        assert body["error_count"] == 1
        assert body["errors"][0]["row_number"] == 3
        assert "already registered" in body["errors"][0]["reason"]
        assert len(body["activation_tokens"]) == 2
        assert {s.email for s in _students(db_session, uni_id)} == {
            "carol@example.org", "dave@example.org",
        }

    def test_db_uniqueness_violation_keeps_other_rows(
        self, client: TestClient, db_session, make_founding_admin, monkeypatch
    ):
        # Bypass the Python duplicate check so the DB constraint fires.
        monkeypatch.setattr(
            student_import_service, "_find_existing", lambda *a, **k: None
        )
        uni_id, admin_id = make_founding_admin()
        csv_data = _csv([
            ["S1", "Erin", "erin@example.org", "Math"],
            ["S2", "Erin Again", "erin@example.org", "Math"],
            ["S3", "Frank", "frank@example.org", "Math"],
        ])
        r = client.post(
            "/students/import",
            files={"file": ("s.csv", csv_data, "text/csv")},
            headers=_admin_headers(db_session, admin_id),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["success_count"] == 2
        assert body["error_count"] == 1
        assert body["errors"][0]["reason"] == "Database uniqueness violation."
        assert len(body["activation_tokens"]) == 2
        assert {s.email for s in _students(db_session, uni_id)} == {
            "erin@example.org", "frank@example.org",
        }


# ======================================================================
# Login tokens on /auth/student/activate
# ======================================================================

class TestLoginTokenConsumption:
    def test_login_token_works_once_for_active_student(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, "active")
        token = _add_login_token(db_session, student.id)

        first = client.post("/auth/student/activate", json={"token": token})
        assert first.status_code == 200
        assert first.json()["member"]["status"] == "active"

        second = client.post("/auth/student/activate", json={"token": token})
        assert second.status_code == 401

    def test_login_token_rejected_for_pending_student(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, "pending")
        token = _add_login_token(db_session, student.id)

        r = client.post("/auth/student/activate", json={"token": token})
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_token"

        db_session.expire_all()
        assert db_session.get(UniversityMember, student.id).status == "pending"
        row = db_session.execute(
            select(StudentAuthToken).where(StudentAuthToken.member_id == student.id)
        ).scalar_one()
        assert row.consumed_at is None
