"""
Tests for get_current_student and the student profile endpoints
(GET/PATCH /students/me).
"""
import uuid

from fastapi.testclient import TestClient

from tests.session_helper import add_test_session
from app.core import security
from app.models.membership import UniversityMember


def _make_student(
    db_session,
    uni_id,
    *,
    status="active",
    email=None,
    admission="S001",
    course="Math",
):
    student = UniversityMember(
        id=uuid.uuid4(),
        university_id=uni_id,
        email=email or f"student-{uuid.uuid4().hex[:8]}@example.org",
        full_name="Test Student",
        role="student",
        status=status,
        is_founding_admin=False,
        admission_number=admission,
        course=course,
    )
    db_session.add(student)
    db_session.commit()
    add_test_session(db_session, student)
    return student


def _headers_for(member):
    token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
        session_id=str(member.id),
    )
    return {"Authorization": f"Bearer {token}"}


def _admin_headers(db_session, admin_id):
    return _headers_for(db_session.get(UniversityMember, admin_id))


# ======================================================================
# get_current_student (exercised through GET /students/me)
# ======================================================================

class TestGetCurrentStudent:
    def test_no_auth_header_is_401(self, client: TestClient):
        assert client.get("/students/me").status_code == 401

    def test_garbage_token_is_401(self, client: TestClient):
        r = client.get("/students/me", headers={"Authorization": "Bearer nope"})
        assert r.status_code == 401

    def test_admin_token_rejected_on_student_route(
        self, client: TestClient, db_session, make_founding_admin
    ):
        _uni, admin_id = make_founding_admin()
        r = client.get(
            "/students/me", headers=_admin_headers(db_session, admin_id)
        )
        assert r.status_code == 401

    def test_student_token_rejected_on_admin_route(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.get("/elections", headers=_headers_for(student))
        assert r.status_code == 401

    def test_revoked_student_blocked(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, status="revoked")
        r = client.get("/students/me", headers=_headers_for(student))
        assert r.status_code == 401

    def test_pending_student_blocked(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, status="pending")
        r = client.get("/students/me", headers=_headers_for(student))
        assert r.status_code == 401


# ======================================================================
# GET /students/me
# ======================================================================

class TestGetProfile:
    def test_returns_own_profile(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(
            db_session, uni_id, email="alice@example.org",
            admission="S100", course="Physics",
        )
        r = client.get("/students/me", headers=_headers_for(student))
        assert r.status_code == 200
        body = r.json()
        assert body["id"] == str(student.id)
        assert body["email"] == "alice@example.org"
        assert body["admission_number"] == "S100"
        assert body["course"] == "Physics"
        assert body["profile_picture_url"] is None
        assert body["university_id"] == str(uni_id)
        assert body["university_name"].startswith("Test University")

    def test_never_exposes_id_number_hash(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.get("/students/me", headers=_headers_for(student))
        assert r.status_code == 200
        assert "id_number_hash" not in r.json()
        assert "role" not in r.json()


# ======================================================================
# PATCH /students/me
# ======================================================================

class TestPatchProfile:
    def test_update_course_persists(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, course="Math")
        r = client.patch(
            "/students/me",
            json={"course": "  Engineering  "},
            headers=_headers_for(student),
        )
        assert r.status_code == 200
        assert r.json()["course"] == "Engineering"

        db_session.expire_all()
        assert db_session.get(UniversityMember, student.id).course == "Engineering"

    def test_update_picture_and_clear_it(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        headers = _headers_for(student)

        r = client.patch(
            "/students/me",
            json={"profile_picture_url": "https://cdn.example.org/a.png"},
            headers=headers,
        )
        assert r.status_code == 200
        assert r.json()["profile_picture_url"] == "https://cdn.example.org/a.png"

        r = client.patch(
            "/students/me", json={"profile_picture_url": None}, headers=headers
        )
        assert r.status_code == 200
        assert r.json()["profile_picture_url"] is None

    def test_http_picture_url_rejected(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.patch(
            "/students/me",
            json={"profile_picture_url": "http://insecure.example.org/a.png"},
            headers=_headers_for(student),
        )
        assert r.status_code == 422

    def test_overlong_picture_url_rejected(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.patch(
            "/students/me",
            json={"profile_picture_url": "https://x.org/" + "a" * 500},
            headers=_headers_for(student),
        )
        assert r.status_code == 422

    def test_blank_course_rejected(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.patch(
            "/students/me", json={"course": "   "},
            headers=_headers_for(student),
        )
        assert r.status_code == 422

    def test_admin_controlled_fields_rejected(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, admission="S200")
        headers = _headers_for(student)
        for body in (
            {"full_name": "New Name"},
            {"email": "other@example.org"},
            {"admission_number": "S999"},
            {"role": "admin"},
            {"status": "active"},
            {"course": "Math", "full_name": "Sneaky"},
        ):
            r = client.patch("/students/me", json=body, headers=headers)
            assert r.status_code == 422, body

        db_session.expire_all()
        fresh = db_session.get(UniversityMember, student.id)
        assert fresh.full_name == "Test Student"
        assert fresh.admission_number == "S200"
        assert fresh.role == "student"

    def test_empty_body_is_400(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id)
        r = client.patch(
            "/students/me", json={}, headers=_headers_for(student)
        )
        assert r.status_code == 400
        assert r.json()["detail"]["error"] == "no_changes"

    def test_patch_only_touches_caller(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_a, _admin_a = make_founding_admin()
        uni_b, _admin_b = make_founding_admin()
        alice = _make_student(db_session, uni_a, admission="A1", course="Law")
        bob = _make_student(db_session, uni_b, admission="B1", course="Art")

        r = client.patch(
            "/students/me", json={"course": "Medicine"},
            headers=_headers_for(alice),
        )
        assert r.status_code == 200

        db_session.expire_all()
        assert db_session.get(UniversityMember, alice.id).course == "Medicine"
        assert db_session.get(UniversityMember, bob.id).course == "Art"

    def test_revoked_student_cannot_patch(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, _admin = make_founding_admin()
        student = _make_student(db_session, uni_id, status="revoked")
        r = client.patch(
            "/students/me", json={"course": "Math"},
            headers=_headers_for(student),
        )
        assert r.status_code == 401
