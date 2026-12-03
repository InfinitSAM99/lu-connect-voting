"""
HTTP-level tests through FastAPI's TestClient.

These tests go through the full FastAPI pipeline:
  request parsing → Pydantic validation → auth dependency → route
  → service layer → DB → response serialization → error mapping
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core import security
from app.main import app
from app.models.membership import (
    AdminInvitationCode,
    UniversityMember,
)
from app.services import auth_service


def _login_as_founding(
    client: TestClient, db_session, founding_id: uuid.UUID
) -> dict[str, str]:
    """
    Helper: create a valid access token for a founding admin and
    return the Authorization header dict.
    """
    member = db_session.get(UniversityMember, founding_id)
    assert member is not None
    token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )
    return {"Authorization": f"Bearer {token}"}


# ======================================================================
# /health — sanity
# ======================================================================

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "healthy"}


# ======================================================================
# /auth/consume-code
# ======================================================================

class TestConsumeCodeEndpoint:
    def test_success_returns_tokens(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]

        r = client.post(
            "/auth/consume-code",
            json={"email": "sub@example.org", "code": display_code},
        )
        assert r.status_code == 200
        body = r.json()
        assert "access_token" in body
        assert body["refresh_token"].startswith("lu_rt_")
        assert body["token_type"] == "Bearer"
        assert body["expires_in"] > 0
        assert body["member"]["email"] == "sub@example.org"
        assert body["member"]["status"] == "active"

    def test_wrong_email_returns_401(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]

        r = client.post(
            "/auth/consume-code",
            json={"email": "wrong@example.org", "code": display_code},
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_code"

    def test_wrong_code_returns_401(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        r = client.post(
            "/auth/consume-code",
            json={"email": "sub@example.org", "code": "LU-ZZZZ-ZZZZ"},
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_code"

    def test_expired_code_returns_401_with_code_expired(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]

        now = datetime.now(timezone.utc)
        db_session.execute(
            update(AdminInvitationCode).values(
                created_at=now - timedelta(hours=2),
                expires_at=now - timedelta(hours=1),
            )
        )
        db_session.commit()

        r = client.post(
            "/auth/consume-code",
            json={"email": "sub@example.org", "code": display_code},
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "code_expired"

    def test_missing_body_returns_422(self, client):
        r = client.post("/auth/consume-code", json={})
        assert r.status_code == 422

    def test_invalid_email_format_returns_422(self, client):
        r = client.post(
            "/auth/consume-code",
            json={"email": "not-an-email", "code": "LU-AAAA-AAAA"},
        )
        assert r.status_code == 422


# ======================================================================
# /auth/refresh
# ======================================================================

class TestRefreshEndpoint:
    def test_valid_refresh_returns_new_access_token(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]
        consumed = auth_service.consume_code(
            db_session, email="sub@example.org", code=display_code
        )
        db_session.commit()

        r = client.post(
            "/auth/refresh",
            json={"refresh_token": consumed.refresh_token},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["token_type"] == "Bearer"
        assert body["expires_in"] > 0
        claims = security.verify_access_token(body["access_token"])
        assert claims["sub"] == str(consumed.member.id)

    def test_bad_format_returns_401(self, client):
        r = client.post(
            "/auth/refresh", json={"refresh_token": "not-a-token"}
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"

    def test_unknown_token_returns_401(self, client, db_session):
        r = client.post(
            "/auth/refresh", json={"refresh_token": "lu_rt_" + "A" * 43}
        )
        assert r.status_code == 401
        assert r.json()["detail"]["error"] == "invalid_refresh_token"


# ======================================================================
# /auth/issue-code (requires auth)
# ======================================================================

class TestIssueCodeEndpoint:
    def test_unauthenticated_returns_401(self, client):
        r = client.post(
            "/auth/issue-code",
            json={"email": "x@example.org", "full_name": "X"},
        )
        assert r.status_code == 401

    def test_non_founding_admin_returns_403(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]
        sub = auth_service.consume_code(
            db_session, email="sub@example.org", code=display_code
        )
        db_session.commit()
        headers = _login_as_founding(client, db_session, sub.member.id)

        r = client.post(
            "/auth/issue-code",
            json={"email": "other@example.org", "full_name": "Other"},
            headers=headers,
        )
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "permission_denied"

    def test_founding_admin_can_issue(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        headers = _login_as_founding(client, db_session, founding_id)

        r = client.post(
            "/auth/issue-code",
            json={"email": "new@example.org", "full_name": "New Admin"},
            headers=headers,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["email"] == "new@example.org"
        assert body["delivered"] is True
        assert body["delivery_mode"] in ("resend", "dev_log")
        assert "member_id" in body
        assert "expires_at" in body


# ======================================================================
# /auth/revoke-all (requires auth)
# ======================================================================

class TestRevokeAllEndpoint:
    def test_unauthenticated_returns_401(self, client):
        r = client.post(
            "/auth/revoke-all",
            json={"member_id": str(uuid.uuid4())},
        )
        assert r.status_code == 401

    def test_self_revoke_returns_403(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        headers = _login_as_founding(client, db_session, founding_id)

        r = client.post(
            "/auth/revoke-all",
            json={"member_id": str(founding_id)},
            headers=headers,
        )
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "permission_denied"

    def test_cross_university_revoke_returns_403(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_a, founding_a = make_founding_admin(email="a@example.org")
        uni_b, founding_b = make_founding_admin(email="b@example.org")

        headers = _login_as_founding(client, db_session, founding_a)
        r = client.post(
            "/auth/revoke-all",
            json={"member_id": str(founding_b)},
            headers=headers,
        )
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "permission_denied"

    def test_founding_admin_can_revoke_sub_admin(
        self, client, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        db_session.commit()
        display_code = mock_resend.calls[0]["display_code"]
        sub = auth_service.consume_code(
            db_session, email="sub@example.org", code=display_code
        )
        db_session.commit()

        headers = _login_as_founding(client, db_session, founding_id)
        r = client.post(
            "/auth/revoke-all",
            json={"member_id": str(sub.member.id)},
            headers=headers,
        )
        assert r.status_code == 200
        body = r.json()
        assert body["revoked_member_id"] == str(sub.member.id)
        assert body["sessions_revoked"] >= 1
        assert body["member_status"] == "revoked"

        db_session.expire_all()
        refreshed = db_session.get(UniversityMember, sub.member.id)
        assert refreshed.status == "revoked"
