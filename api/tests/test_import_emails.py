"""Activation emails sent after a CSV import."""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.models.membership import UniversityMember
from app.services.email_service import EmailDeliveryError, EmailResult


class MagicLinkRecorder:
    def __init__(self):
        self.calls = []
        self.fail_for: set[str] = set()

    def __call__(self, *, to_email, token, purpose):
        if to_email in self.fail_for:
            raise EmailDeliveryError("boom")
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


def _upload(client, db_session, admin_id, rows):
    return client.post(
        "/students/import",
        files={"file": ("s.csv", _csv(rows), "text/csv")},
        headers=_admin_headers(db_session, admin_id),
    )


class TestImportEmails:
    def test_each_created_student_gets_activation_email(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        _uni, admin_id = make_founding_admin()
        r = _upload(client, db_session, admin_id, [
            ["S1", "Alice", "alice@example.org", "Math"],
            ["S2", "Bad Email", "not-an-email", "Math"],
            ["S3", "Bob", "bob@example.org", "Math"],
        ])
        assert r.status_code == 200
        body = r.json()
        assert body["success_count"] == 2
        assert body["emails_queued"] == 2

        assert {c["to_email"] for c in mock_magic_link.calls} == {
            "alice@example.org", "bob@example.org",
        }
        assert all(c["purpose"] == "activation" for c in mock_magic_link.calls)

        # The emailed token really activates the account.
        alice = next(
            c for c in mock_magic_link.calls if c["to_email"] == "alice@example.org"
        )
        act = client.post("/auth/student/activate", json={"token": alice["token"]})
        assert act.status_code == 200
        assert act.json()["member"]["status"] == "active"

    def test_one_failed_email_does_not_fail_import_or_others(
        self, client: TestClient, db_session, make_founding_admin, mock_magic_link
    ):
        _uni, admin_id = make_founding_admin()
        mock_magic_link.fail_for = {"alice@example.org"}
        r = _upload(client, db_session, admin_id, [
            ["S1", "Alice", "alice@example.org", "Math"],
            ["S2", "Bob", "bob@example.org", "Math"],
        ])
        assert r.status_code == 200
        body = r.json()
        assert body["success_count"] == 2
        assert body["emails_queued"] == 2
        assert [c["to_email"] for c in mock_magic_link.calls] == ["bob@example.org"]
