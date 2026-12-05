"""
Authentication service for LU-CONNECT-VOTING.

This module contains the business logic for admin authentication:
issuing one-time codes, consuming them into tokens, refreshing access
tokens, and revoking sessions. It deliberately knows nothing about
HTTP — every function takes a SQLAlchemy Session and returns plain
Python values. The router layer (app/api/routes/auth.py) is
responsible for translating HTTP errors, marshalling Pydantic
schemas, and enforcing request authentication.

Transaction model
-----------------
Every public function expects the caller to have opened a transaction
(`with session.begin(): ...`) and to commit on success. This service
never calls `session.commit()` itself. Reasons:
- Callers (routers, tests, scripts) decide transaction boundaries.
- Atomicity is explicit: either the DB write and the token issue both
  succeed, or neither does.
- Tests can roll back after each call without leaking state.

Design invariants (do not violate without updating this docstring)
------------------------------------------------------------------
1. Only SUB-ADMIN codes are issued by this service. Founding-admin
   codes originate outside it (from LU INFINIT provisioning). This
   prevents a compromised founding admin from reissuing their own
   founding code.
2. Issuing a new code expires all prior UNCONSUMED codes for the
   same member. At most one live code per member at any time.
3. Codes are consumed BEFORE tokens are minted. If token minting
   fails after the code is marked consumed, the user must request a
   new code. This is safer than the reverse order.
4. Email is sent after the code is persisted. If the email fails,
   the code row exists but is unreachable — the caller must handle
   EmailDeliveryError (typically returning 5xx).
5. The 15-admin cap is checked here for a friendly error AND is
   enforced by the DB trigger as the safety net. Both must pass.
6. Codes accept either raw (8 chars) or display form (LU-XXXX-XXXX)
   as input. Only the raw form is hashed and stored.
7. A `revoked` member cannot consume a code. They must be re-invited
   via a fresh issue_code_for_sub_admin call.
8. Refresh tokens are stored hashed in their prefixed form
   ("lu_rt_..."). The plaintext raw form never touches the database.
9. All timestamps are timezone-aware UTC.
10. Revocation marks status='revoked' AND expires all sessions.
    Access tokens remain valid until natural expiry (≤15 min); the
    auth middleware additionally checks status='active' on every
    request, so a revoked member cannot use their remaining access
    token in practice.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.models.membership import (
    AdminInvitationCode,
    AdminSession,
    UniversityMember,
)
from app.services.email_service import (
    EmailDeliveryError,
    send_admin_one_time_code,
)

logger = logging.getLogger(__name__)


# ======================================================================
# Exceptions
# ======================================================================

class AuthError(Exception):
    """Base class for all auth-service errors. Router maps these to HTTP."""


class MemberNotFound(AuthError):
    """No university_members row matched the input."""


class InvalidCode(AuthError):
    """The code is expired, consumed, wrong, or otherwise unusable."""


class CodeExpired(InvalidCode):
    """Concrete subclass for a nicer error message on the client."""


class PermissionDenied(AuthError):
    """The caller is authenticated but not allowed to do this."""


class AdminCapReached(AuthError):
    """The 15-admin limit for this university has been reached."""


class InvalidRefreshToken(AuthError):
    """The refresh token is missing, expired, revoked, or unknown."""


# ======================================================================
# Result objects
# ======================================================================

@dataclass(frozen=True)
class IssuedCodeResult:
    member_id: uuid.UUID
    email: str
    delivered: bool
    delivery_mode: str  # "resend" or "dev_log"
    expires_at: datetime


@dataclass(frozen=True)
class ConsumedCodeResult:
    access_token: str
    refresh_token: str
    expires_in: int  # seconds
    member: UniversityMember


# ======================================================================
# Internal helpers
# ======================================================================

def _normalize_otp_code(code: str) -> str:
    """
    Convert either the raw form ("ABCD1234") or the display form
    ("LU-ABCD-1234") to the canonical raw form.

    Only the canonical raw form is hashed and stored. This helper
    is the single place that knows how codes are formatted.
    """
    s = code.strip().upper()
    prefix = settings.LU_OTP_PREFIX.upper()
    if s.startswith(prefix):
        s = s[len(prefix):]
    s = s.replace("-", "").replace(" ", "")
    return s


def _load_member_by_email(
    session: Session, *, university_id: uuid.UUID | None, email: str
) -> UniversityMember | None:
    """
    Load a university_members row by email.

    If `university_id` is provided, scoped to that university (used
    where we know the tenant from the caller's context). If None, the
    lookup is by email only — safe ONLY because at consume time the
    caller has NOT yet authenticated, so we must find the member from
    their claimed email. In that case, uniqueness across the platform
    is not required by the schema (email is unique per university,
    not globally). We therefore return the FIRST match deterministically
    ordered by created_at, and document this.

    If two universities have a member with the same email, the
    correct long-term fix is for the consume-code request to also
    include a university slug. This is a known limitation of the
    current schema and is deferred; the frontend's login flow already
    asks the user to choose a university first.
    """
    q = select(UniversityMember).where(UniversityMember.email == email)
    if university_id is not None:
        q = q.where(UniversityMember.university_id == university_id)
    q = q.order_by(UniversityMember.created_at.asc()).limit(1)
    return session.execute(q).scalar_one_or_none()


def _active_admin_count(session: Session, *, university_id: uuid.UUID) -> int:
    """Count admins in pending or active state for a university."""
    q = select(UniversityMember.id).where(
        UniversityMember.university_id == university_id,
        UniversityMember.role == "admin",
        UniversityMember.status.in_(["pending", "active"]),
    )
    return len(session.execute(q).all())


def _expire_open_codes_for_member(
    session: Session, *, member_id: uuid.UUID
) -> None:
    """
    Mark any currently-unconsumed, unexpired codes for a member as
    expired. Used when issuing a new code, so at most one live code
    exists per member at any time.
    """
    now = datetime.now(timezone.utc)
    session.execute(
        update(AdminInvitationCode)
        .where(
            AdminInvitationCode.member_id == member_id,
            AdminInvitationCode.consumed_at.is_(None),
            AdminInvitationCode.expires_at > now,
        )
        .values(expires_at=now)
    )


def _verify_otp_for_member(
    session: Session, *, member: UniversityMember, raw_code: str
) -> AdminInvitationCode:
    """
    Find the single matching, unconsumed, unexpired code for a member
    whose hash matches `raw_code`. Returns the code row, or raises
    InvalidCode / CodeExpired with a specific reason.

    Because there can be at most one live code per member (enforced
    by _expire_open_codes_for_member), we only need to check the most
    recent unconsumed row.
    """
    now = datetime.now(timezone.utc)
    # Order by expires_at DESC (not created_at): within a single
    # transaction, several code rows can share the same server-default
    # created_at (Postgres now() is transaction-start time), which
    # makes created_at-based ordering non-deterministic. The most
    # recently issued code always has the furthest expiry because the
    # TTL for a given role is constant.
    row = session.execute(
        select(AdminInvitationCode)
        .where(
            AdminInvitationCode.member_id == member.id,
            AdminInvitationCode.consumed_at.is_(None),
        )
        .order_by(AdminInvitationCode.expires_at.desc())
        .limit(1)
        # Row lock: two simultaneous requests with the same code take
        # turns, and the second sees it consumed.
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()

    if row is None:
        raise InvalidCode("No active code for this email. Request a new one.")

    if row.expires_at <= now:
        raise CodeExpired("This code has expired. Request a new one.")

    if not security.verify_secret(raw_code, row.code_hash):
        raise InvalidCode("Invalid code.")

    return row


def _load_live_session_for_refresh(
    session: Session, *, prefixed_refresh_token: str
) -> AdminSession:
    """
    Load the one live session named by the refresh token, then verify
    the token against its stored hash (one Argon2 check).

    The token carries its session id (lu_rt_<id>_<secret>), so there is
    no scan over other sessions. Any failure (malformed, unknown id,
    expired or revoked, wrong secret) raises the same
    InvalidRefreshToken so callers cannot tell them apart.
    """
    parsed = security.parse_refresh_token(prefixed_refresh_token)
    if parsed is None:
        raise InvalidRefreshToken("Refresh token is invalid or expired.")
    session_id, _secret = parsed

    # RLS: resolve the tenant from the session id first.
    from sqlalchemy import text
    from app.core.database import set_tenant

    uid = session.execute(
        text("SELECT tenant_for_session(:i)"), {"i": session_id}
    ).scalar()
    if uid is not None:
        set_tenant(session, uid)

    now = datetime.now(timezone.utc)
    row = session.execute(
        select(AdminSession).where(
            AdminSession.id == session_id,
            AdminSession.expires_at > now,
        )
    ).scalar_one_or_none()

    if row is None or not security.verify_secret(
        prefixed_refresh_token, row.token_hash
    ):
        raise InvalidRefreshToken("Refresh token is invalid or expired.")
    return row


# ======================================================================
# Public service functions
# ======================================================================

def issue_code_for_sub_admin(
    session: Session,
    *,
    caller_member_id: uuid.UUID,
    target_email: str,
    target_full_name: str,
) -> IssuedCodeResult:
    """
    Founding admin invites a sub-admin by email.

    Steps:
      1. Load caller; require role='admin', is_founding_admin=True,
         status='active'.
      2. If a member with target_email already exists in this
         university, and is not revoked → PermissionDenied (cannot
         silently overwrite). If revoked, we REUSE the row: reset to
         pending, issue a fresh code.
      3. Otherwise create a new pending member row.
      4. Enforce 15-admin cap pre-check (friendly error). The DB
         trigger enforces it again at INSERT/UPDATE time.
      5. Expire any prior unconsumed codes for the target member.
      6. Generate new code, hash it, insert AdminInvitationCode.
      7. Send email. If send fails, raise EmailDeliveryError — the
         code row exists but the user never receives it; they must
         request a new code (which expires the orphan).

    Returns IssuedCodeResult. Does NOT commit; caller does.
    """
    caller = session.get(UniversityMember, caller_member_id)
    if caller is None:
        raise PermissionDenied("Caller not found.")
    if caller.role != "admin":
        raise PermissionDenied("Only admins can invite sub-admins.")
    if not caller.is_founding_admin:
        raise PermissionDenied("Only the founding admin can invite sub-admins.")
    if caller.status != "active":
        raise PermissionDenied("Caller's account is not active.")

    target_email_norm = target_email.strip().lower()
    existing = session.execute(
        select(UniversityMember)
        .where(
            UniversityMember.university_id == caller.university_id,
            UniversityMember.email == target_email_norm,
        )
        .limit(1)
    ).scalar_one_or_none()

    if existing is not None and existing.status != "revoked":
        raise PermissionDenied(
            "An admin with this email already exists at your university."
        )

    if existing is not None:
        target = existing
        target.status = "pending"
        target.full_name = target_full_name
        target.role = "admin"
        target.is_founding_admin = False
    else:
        target = UniversityMember(
            id=uuid.uuid4(),
            university_id=caller.university_id,
            email=target_email_norm,
            full_name=target_full_name,
            role="admin",
            status="pending",
            is_founding_admin=False,
            id_number_hash=None,
            admission_number=None,
        )
        session.add(target)
        session.flush()  # assign id, run DB trigger

    if _active_admin_count(session, university_id=caller.university_id) > 15:
        # Should never trigger if the DB trigger is working, but a
        # pre-check makes the error friendly and is defense-in-depth.
        raise AdminCapReached(
            "This university already has the maximum of 15 admins."
        )

    _expire_open_codes_for_member(session, member_id=target.id)

    raw_code, display_code = security.generate_otp_code()
    ttl = timedelta(minutes=settings.LU_OTP_TTL_MINUTES_SUBADMIN)
    expires_at = datetime.now(timezone.utc) + ttl
    session.add(
        AdminInvitationCode(
            id=uuid.uuid4(),
            member_id=target.id,
            code_hash=security.hash_secret(raw_code),
            expires_at=expires_at,
        )
    )
    session.flush()

    email_result = send_admin_one_time_code(
        to_email=target.email,
        display_code=display_code,
        is_founding_admin=False,
    )

    logger.info(
        "Issued sub-admin code for member=%s university=%s delivered=%s",
        target.id,
        target.university_id,
        email_result.delivered,
    )

    return IssuedCodeResult(
        member_id=target.id,
        email=target.email,
        delivered=email_result.delivered,
        delivery_mode=email_result.mode,
        expires_at=expires_at,
    )


def consume_code(
    session: Session,
    *,
    email: str,
    code: str,
) -> ConsumedCodeResult:
    """
    Exchange an admin one-time code for access + refresh tokens.

    Works for both founding admins (first login) and sub-admins
    (subsequent invitations). The service does NOT distinguish them
    for the auth flow — it just needs to know which `university_members`
    row the code belongs to.

    Steps:
      1. Normalize code to raw form.
      2. Find the member by email. If none → InvalidCode (NOT
         MemberNotFound — don't leak which emails exist).
      3. If member is revoked → InvalidCode.
      4. Verify the code hash, expiry, and consumed status.
      5. Mark code consumed.
      6. If member was pending, flip to active.
      7. Mint access + refresh tokens. Store refresh hash in
         admin_sessions.
      8. Return ConsumedCodeResult.

    Does NOT commit; caller does.
    """
    raw_code = _normalize_otp_code(code)
    if not raw_code:
        raise InvalidCode("Empty code.")

    # RLS: resolve the tenant from the claimed admin email first.
    # NULL (unknown email, or admin at 2+ universities) fails closed.
    from sqlalchemy import text
    from app.core.database import set_tenant

    uid = session.execute(
        text("SELECT tenant_for_admin_email(:e)"),
        {"e": email.strip().lower()},
    ).scalar()
    if uid is not None:
        set_tenant(session, uid)

    member = _load_member_by_email(
        session, university_id=None, email=email.strip().lower()
    )
    if member is None:
        # Constant-time-ish: same error for "no such email" and
        # "wrong code for existing email" so we don't leak existence.
        raise InvalidCode("Invalid email or code.")

    if member.status == "revoked":
        raise InvalidCode("This account has been revoked.")

    code_row = _verify_otp_for_member(
        session, member=member, raw_code=raw_code
    )

    # Consume BEFORE minting tokens.
    code_row.consumed_at = datetime.now(timezone.utc)

    if member.status == "pending":
        member.status = "active"

    access_token = security.sign_access_token(
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )

    session_id = uuid.uuid4()
    _raw_refresh, prefixed_refresh = security.generate_refresh_token(session_id)
    refresh_ttl = timedelta(days=settings.LU_JWT_REFRESH_TTL_DAYS)
    refresh_expires_at = datetime.now(timezone.utc) + refresh_ttl

    session.add(
        AdminSession(
            id=session_id,
            member_id=member.id,
            token_hash=security.hash_secret(prefixed_refresh),
            device_label=None,
            last_used_at=datetime.now(timezone.utc),
            expires_at=refresh_expires_at,
        )
    )
    session.flush()

    logger.info(
        "Consumed code for member=%s university=%s",
        member.id,
        member.university_id,
    )

    return ConsumedCodeResult(
        access_token=access_token,
        refresh_token=prefixed_refresh,
        expires_in=settings.LU_JWT_ACCESS_TTL_MINUTES * 60,
        member=member,
    )


def refresh_access_token(
    session: Session,
    *,
    refresh_token: str,
) -> str:
    """
    Exchange a refresh token for a new access token.

    Steps:
      1. Find a live AdminSession row whose hash matches.
      2. Load the member. If revoked → InvalidRefreshToken.
      3. Update session.last_used_at (rolling 30-day window).
      4. Mint a new access token from the member's current claims.

    Returns the new access token string. Does NOT rotate the refresh
    token itself — the same refresh token stays valid until expiry or
    revocation. Rotation is deferred to Milestone 10 hardening.

    Does NOT commit; caller does.
    """
    if not refresh_token.startswith("lu_rt_"):
        raise InvalidRefreshToken("Refresh token has wrong format.")

    session_row = _load_live_session_for_refresh(
        session, prefixed_refresh_token=refresh_token
    )

    member = session.get(UniversityMember, session_row.member_id)
    if member is None:
        raise InvalidRefreshToken("Session points to missing member.")
    if member.status != "active":
        raise InvalidRefreshToken("Member is not active.")

    session_row.last_used_at = datetime.now(timezone.utc)

    access_token = security.sign_access_token(
        session_id=str(session_row.id),
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )

    logger.info(
        "Refreshed access token for member=%s", member.id
    )

    return access_token


def revoke_all_sessions(
    session: Session,
    *,
    caller_member_id: uuid.UUID,
    target_member_id: uuid.UUID,
) -> int:
    """
    Founding admin revokes all sessions for another admin in the same
    university, and marks that admin as revoked.

    Rules:
      - Caller must be an active founding admin.
      - Target must exist, be in the same university, be role='admin',
        and NOT be the caller themselves.
      - All live AdminSession rows for the target get expires_at
        collapsed to created_at + 1 microsecond, so they are
        immediately rejected by _load_live_session_for_refresh
        without violating ck_session_expiry_after_creation.
      - Target's status becomes 'revoked'.

    Returns the number of sessions expired. Does NOT commit; caller does.
    """
    caller = session.get(UniversityMember, caller_member_id)
    if caller is None:
        raise PermissionDenied("Caller not found.")
    if caller.role != "admin" or not caller.is_founding_admin:
        raise PermissionDenied("Only the founding admin can revoke admins.")
    if caller.status != "active":
        raise PermissionDenied("Caller's account is not active.")
    if caller.id == target_member_id:
        raise PermissionDenied(
            "Founding admins cannot revoke their own sessions through "
            "this endpoint. Contact LU INFINIT."
        )

    target = session.get(UniversityMember, target_member_id)
    if target is None:
        raise PermissionDenied("Target member not found.")
    if target.university_id != caller.university_id:
        raise PermissionDenied(
            "Cannot revoke a member from a different university."
        )
    if target.role != "admin":
        raise PermissionDenied("Only admins can be revoked via this endpoint.")
    if target.status == "revoked":
        # Idempotent: return 0 rather than erroring, so retries are safe.
        return 0

    # Revoke by collapsing expiry to created_at + 1 microsecond.
    # Rationale:
    # - The check constraint ck_session_expiry_after_creation requires
    #   expires_at > created_at. Setting expires_at = now() would
    #   violate it whenever now <= created_at, which happens if the
    #   revocation runs in the same second as session creation or if
    #   the DB clock and Python clock differ.
    # - created_at + 1 microsecond is always > created_at (satisfies
    #   the constraint) and always <= now (since created_at is in the
    #   past by the time any caller exists), so the session is
    #   immediately rejected by _load_live_session_for_refresh.
    # - We filter on expires_at > now() so already-expired sessions
    #   don't count toward revoked_count.
    result = session.execute(
        update(AdminSession)
        .where(
            AdminSession.member_id == target.id,
            AdminSession.expires_at > func.now(),
        )
        .values(expires_at=AdminSession.created_at + text("interval '1 microsecond'"))
    )
    revoked_count = result.rowcount or 0

    target.status = "revoked"

    logger.info(
        "Revoked member=%s university=%s sessions=%s by caller=%s",
        target.id,
        target.university_id,
        revoked_count,
        caller.id,
    )

    return revoked_count
