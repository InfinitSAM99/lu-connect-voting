"""
Integration tests for the OTP lifecycle against a real DB.

Every test runs inside a transaction that is rolled back at the end
(see conftest.db_session). Emails are mocked (conftest.mock_resend).

These tests exercise the full service layer:
  auth_service.issue_code_for_sub_admin
  auth_service.consume_code
against real Postgres constraints and triggers.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text, update

from app.models.membership import (
    AdminInvitationCode,
    UniversityMember,
)
from app.services import auth_service


# ======================================================================
# Happy path
# ======================================================================

class TestIssueAndConsume:
    def test_founding_admin_issues_code_to_sub_admin(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()

        result = auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )

        assert result.email == "sub@example.org"
        assert result.delivered is True
        assert len(mock_resend.calls) == 1
        assert mock_resend.calls[0]["to_email"] == "sub@example.org"
        assert mock_resend.calls[0]["is_founding_admin"] is False
        # display code has the LU- prefix
        assert mock_resend.calls[0]["display_code"].startswith("LU-")

        # A pending member row exists
        member = db_session.execute(
            select(UniversityMember).where(
                UniversityMember.email == "sub@example.org",
                UniversityMember.university_id == uni_id,
            )
        ).scalar_one()
        assert member.status == "pending"
        assert member.role == "admin"
        assert member.is_founding_admin is False

        # Exactly one unconsumed code exists
        codes = db_session.execute(
            select(AdminInvitationCode).where(
                AdminInvitationCode.member_id == member.id,
                AdminInvitationCode.consumed_at.is_(None),
            )
        ).scalars().all()
        assert len(codes) == 1

    def test_sub_admin_consumes_code_and_becomes_active(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]

        result = auth_service.consume_code(
            db_session,
            email="sub@example.org",
            code=display_code,  # display form must work
        )

        assert result.access_token
        assert result.refresh_token.startswith("lu_rt_")
        assert result.member.email == "sub@example.org"
        assert result.member.status == "active"

        # Code is now consumed
        code = db_session.execute(
            select(AdminInvitationCode).where(
                AdminInvitationCode.member_id == result.member.id,
            )
        ).scalar_one()
        assert code.consumed_at is not None

    def test_consume_accepts_raw_form(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]
        # Strip "LU-" prefix and dashes to get raw form
        raw = display_code.replace("LU-", "").replace("-", "")

        result = auth_service.consume_code(
            db_session, email="sub@example.org", code=raw
        )
        assert result.access_token


# ======================================================================
# Failure paths
# ======================================================================

class TestConsumeFailures:
    def test_consuming_same_code_twice_fails(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]

        auth_service.consume_code(
            db_session, email="sub@example.org", code=display_code
        )
        with pytest.raises(auth_service.InvalidCode):
            auth_service.consume_code(
                db_session, email="sub@example.org", code=display_code
            )

    def test_expired_code_rejected(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]

        # Force-expire the code row. The DB check requires
        # expires_at > created_at, so we shift BOTH into the past
        # while preserving the invariant.
        now = datetime.now(timezone.utc)
        db_session.execute(
            update(AdminInvitationCode)
            .values(
                created_at=now - timedelta(hours=2),
                expires_at=now - timedelta(hours=1),
            )
        )
        db_session.flush()

        with pytest.raises(auth_service.CodeExpired):
            auth_service.consume_code(
                db_session, email="sub@example.org", code=display_code
            )

    def test_wrong_email_rejected(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]

        with pytest.raises(auth_service.InvalidCode):
            auth_service.consume_code(
                db_session,
                email="wrong@example.org",
                code=display_code,
            )

    def test_wrong_code_rejected(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        with pytest.raises(auth_service.InvalidCode):
            auth_service.consume_code(
                db_session,
                email="sub@example.org",
                code="LU-ZZZZ-ZZZZ",
            )

    def test_revoked_member_cannot_consume(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]

        # Revoke the member before consuming
        db_session.execute(
            update(UniversityMember)
            .where(UniversityMember.email == "sub@example.org")
            .values(status="revoked")
        )
        db_session.flush()

        with pytest.raises(auth_service.InvalidCode):
            auth_service.consume_code(
                db_session, email="sub@example.org", code=display_code
            )


# ======================================================================
# Cap / permissions
# ======================================================================

class TestIssueFailures:
    def test_non_founding_admin_cannot_invite(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        # Create a sub-admin (non-founding)
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        display_code = mock_resend.calls[0]["display_code"]
        sub_result = auth_service.consume_code(
            db_session, email="sub@example.org", code=display_code
        )

        with pytest.raises(auth_service.PermissionDenied):
            auth_service.issue_code_for_sub_admin(
                db_session,
                caller_member_id=sub_result.member.id,
                target_email="other@example.org",
                target_full_name="Other",
            )

    def test_duplicate_email_rejected(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        # Try to invite again while first is still pending
        with pytest.raises(auth_service.PermissionDenied):
            auth_service.issue_code_for_sub_admin(
                db_session,
                caller_member_id=founding_id,
                target_email="sub@example.org",
                target_full_name="Sub Admin Again",
            )


# ======================================================================
# Re-issuance semantics
# ======================================================================

class TestReissuance:
    def test_issuing_new_code_expires_old_one(
        self, db_session, make_founding_admin, mock_resend
    ):
        uni_id, founding_id = make_founding_admin()

        # First invite
        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        first_code = mock_resend.calls[0]["display_code"]

        # Since the sub-admin exists (pending, not revoked), a second
        # invite raises PermissionDenied — which is the intended
        # behavior; the sub-admin is already in the system.
        with pytest.raises(auth_service.PermissionDenied):
            auth_service.issue_code_for_sub_admin(
                db_session,
                caller_member_id=founding_id,
                target_email="sub@example.org",
                target_full_name="Sub Admin",
            )

        # Revoke, then re-invite. New code should work; old one should be dead.
        db_session.execute(
            update(UniversityMember)
            .where(UniversityMember.email == "sub@example.org")
            .values(status="revoked")
        )
        db_session.flush()

        auth_service.issue_code_for_sub_admin(
            db_session,
            caller_member_id=founding_id,
            target_email="sub@example.org",
            target_full_name="Sub Admin",
        )
        second_code = mock_resend.calls[1]["display_code"]
        assert second_code != first_code

        # Old code must fail
        with pytest.raises(auth_service.InvalidCode):
            auth_service.consume_code(
                db_session, email="sub@example.org", code=first_code
            )

        # New code succeeds
        result = auth_service.consume_code(
            db_session, email="sub@example.org", code=second_code
        )
        assert result.access_token
