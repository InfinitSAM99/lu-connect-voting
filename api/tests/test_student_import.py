"""
Tests for the student CSV import feature.
"""
import io
import uuid
from fastapi.testclient import TestClient

from app.core import security
from app.models.membership import UniversityMember
from app.main import app
from sqlalchemy import select


def _make_csv(headers, rows):
    """Helper to build an in-memory CSV file for upload."""
    content = ",".join(headers) + "\n"
    for row in rows:
        content += ",".join(str(cell) for cell in row) + "\n"
    return content.encode("utf-8")


def _get_admin_headers(db_session, admin_id):
    """Create an auth header for an admin."""
    member = db_session.get(UniversityMember, admin_id)
    token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )
    return {"Authorization": f"Bearer {token}"}


class TestStudentImport:
    def test_successful_import(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        headers = _get_admin_headers(db_session, admin_id)

        csv_data = _make_csv(
            ["admission_number", "full_name", "email", "course", "id_number"],
            [
                ["S001", "Alice Wanjiku", "alice@example.org", "Computer Science", "12345678"],
                ["S002", "Bob Ochieng", "bob@example.org", "Engineering", None],
            ],
        )

        response = client.post(
            "/students/import",
            files={"file": ("students.csv", csv_data, "text/csv")},
            headers=headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total_rows"] == 2
        assert data["success_count"] == 2
        assert data["error_count"] == 0

        # Verify DB state
        students = db_session.execute(
            select(UniversityMember).where(
                UniversityMember.university_id == uni_id,
                UniversityMember.role == "student",
            )
        ).scalars().all()

        assert len(students) == 2
        alice = next(s for s in students if s.admission_number == "S001")
        assert alice.status == "pending"
        assert alice.id_number_hash is not None  # Hashed successfully
        assert security.verify_secret("12345678", alice.id_number_hash)

    def test_partial_success(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        headers = _get_admin_headers(db_session, admin_id)

        csv_data = _make_csv(
            ["admission_number", "full_name", "email", "course"],
            [
                ["S001", "Valid Student", "valid@example.org", "Math"],
                ["S002", "Invalid Email", "not-an-email", "Math"],
                ["S003", "Missing Course", "missing@example.org", ""],
            ],
        )

        response = client.post(
            "/students/import",
            files={"file": ("students.csv", csv_data, "text/csv")},
            headers=headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["total_rows"] == 3
        assert data["success_count"] == 1
        assert data["error_count"] == 2
        assert len(data["errors"]) == 2
        
        # Row 3 was missing course (Pydantic catches this)
        assert any(e["row_number"] == 3 for e in data["errors"])

    def test_duplicate_admission_number(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        headers = _get_admin_headers(db_session, admin_id)

        # Insert one manually first
        db_session.execute(
            select(UniversityMember) # dummy query to start tx
        )
        member = UniversityMember(
            id=uuid.uuid4(),
            university_id=uni_id,
            email="existing@example.org",
            full_name="Existing Student",
            role="student",
            status="pending",
            is_founding_admin=False,
            admission_number="S001",
        )
        db_session.add(member)
        db_session.commit()

        # Try to upload a CSV with the same admission number
        csv_data = _make_csv(
            ["admission_number", "full_name", "email", "course"],
            [["S001", "Duplicate Student", "new@example.org", "Math"]],
        )

        response = client.post(
            "/students/import",
            files={"file": ("students.csv", csv_data, "text/csv")},
            headers=headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["success_count"] == 0
        assert data["error_count"] == 1
        assert "already registered" in data["errors"][0]["reason"]

    def test_missing_headers_returns_400(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        headers = _get_admin_headers(db_session, admin_id)

        # Missing 'email' and 'course'
        csv_data = _make_csv(
            ["admission_number", "full_name"],
            [["S001", "Alice", "alice@example.org"]],
        )

        response = client.post(
            "/students/import",
            files={"file": ("students.csv", csv_data, "text/csv")},
            headers=headers,
        )

        assert response.status_code == 400
        assert response.json()["detail"]["error"] == "invalid_csv"
        assert "missing required columns" in response.json()["detail"]["message"].lower()

    def test_non_csv_file_returns_400(
        self, client: TestClient, db_session, make_founding_admin
    ):
        uni_id, admin_id = make_founding_admin()
        headers = _get_admin_headers(db_session, admin_id)

        response = client.post(
            "/students/import",
            files={"file": ("students.txt", b"not a csv", "text/plain")},
            headers=headers,
        )

        assert response.status_code == 400
        assert response.json()["detail"]["error"] == "invalid_file"

    def test_student_cannot_import(
        self, client: TestClient, db_session, make_founding_admin
    ):
        # Setup: Create a founding admin, then a student.
        uni_id, admin_id = make_founding_admin()
        
        student = UniversityMember(
            id=uuid.uuid4(),
            university_id=uni_id,
            email="student@example.org",
            full_name="Student",
            role="student",
            status="active",
            is_founding_admin=False,
            admission_number="S001",
        )
        db_session.add(student)
        db_session.commit()
        
        # Log in as the student (role='student')
        token = security.sign_access_token(
            member_id=str(student.id),
            university_id=str(student.university_id),
            role="student",
            is_founding_admin=False,
        )
        headers = {"Authorization": f"Bearer {token}"}

        csv_data = _make_csv(
            ["admission_number", "full_name", "email", "course"],
            [["S002", "Hacker", "hacker@example.org", "Math"]],
        )

        response = client.post(
            "/students/import",
            files={"file": ("students.csv", csv_data, "text/csv")},
            headers=headers,
        )

        # Our get_current_member dependency currently requires role='admin'
        assert response.status_code == 401
