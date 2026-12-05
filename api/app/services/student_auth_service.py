"""
Student authentication via Magic Links (email + secure token).

Flow:
1. Admin uploads CSV -> student created as 'pending'.
2. Background task calls issue_activation_token() for each student.
3. Email goes out with a link containing the plaintext token.
4. Student clicks link -> frontend calls consume_token() with the token.
5. Backend validates, flips status to 'active', returns JWT tokens.
6. Later, if student logs out or gets a new device, they request
   a new login link -> issue_login_token().
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.models.membership import UniversityMember
from app.models.student_auth import StudentAuthToken

logger = logging.getLogger(__name__)


# Token TTLs
ACTIVATION_TTL_DAYS = 7
LOGIN_TTL_MINUTES = 30


class StudentAuthError(Exception):
    """Base class for student auth errors."""


class InvalidStudentToken(StudentAuthError):
    """Token is wrong, expired, consumed, or the student is revoked."""


@dataclass(frozen=True)
class ConsumedStudentToken:
    access_token: str
    refresh_token: str
    expires_in: int
    member: UniversityMember
    replaced_session: bool = False


TOKEN_PREFIX = "lu_activate_"


def _new_token() -> tuple[uuid.UUID, str, str]:
    """Return (row id, plaintext, hash). The plaintext carries the row id."""
    token_id = uuid.uuid4()
    plaintext = f"{TOKEN_PREFIX}{token_id.hex}.{security.generate_secure_token(32)}"
    return token_id, plaintext, security.hash_secret(plaintext)


def _expire_prior_tokens(
    session: Session, *, member_id: uuid.UUID, purpose: str
) -> None:
    """Invalidate all prior unconsumed tokens of the same purpose."""
    now = datetime.now(timezone.utc)
    session.execute(
        update(StudentAuthToken)
        .where(
            StudentAuthToken.member_id == member_id,
            StudentAuthToken.purpose == purpose,
            StudentAuthToken.consumed_at.is_(None),
            StudentAuthToken.expires_at > now,
        )
        # created_at + 1 microsecond always satisfies
        # ck_student_token_expiry and is always in the past, even
        # with clock skew between the app and the database.
        .values(expires_at=StudentAuthToken.created_at + timedelta(microseconds=1))
    )


def issue_activation_token(session: Session, *, member_id: uuid.UUID) -> str:
    """
    Generate a 7-day activation token for a pending student.
    Returns the plaintext token (to be emailed). Only the hash is stored.
    """
    member = session.get(UniversityMember, member_id)
    if member is None:
        raise StudentAuthError("Member not found.")
    if member.role != "student":
        raise StudentAuthError("Not a student.")
    if member.status != "pending":
        raise StudentAuthError(f"Cannot activate a {member.status} student.")

    _expire_prior_tokens(session, member_id=member.id, purpose="activation")

    token_id, plaintext, hashed = _new_token()
    session.add(StudentAuthToken(
        id=token_id,
        member_id=member.id,
        token_hash=hashed,
        purpose="activation",
        expires_at=datetime.now(timezone.utc) + timedelta(days=ACTIVATION_TTL_DAYS),
    ))
    session.flush()

    logger.info("Issued activation token for member=%s", member.id)
    return plaintext


def issue_login_token(session: Session, *, member_id: uuid.UUID) -> str:
    """
    Generate a 30-minute login token for an active student.
    Returns the plaintext token (to be emailed). Only the hash is stored.
    """
    member = session.get(UniversityMember, member_id)
    if member is None:
        raise StudentAuthError("Member not found.")
    if member.role != "student":
        raise StudentAuthError("Not a student.")
    if member.status != "active":
        raise StudentAuthError(f"Cannot login a {member.status} student.")

    _expire_prior_tokens(session, member_id=member.id, purpose="login")

    # Login tokens use the same generator (secure, url-safe).
    token_id, plaintext, hashed = _new_token()
    # Prefix is 'lu_activate_' in the generator, but for login we can
    # leave it — the prefix is cosmetic. Or we can strip it. Keep it
    # for consistency of URL-safe format.
    session.add(StudentAuthToken(
        id=token_id,
        member_id=member.id,
        token_hash=hashed,
        purpose="login",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=LOGIN_TTL_MINUTES),
    ))
    session.flush()

    logger.info("Issued login token for member=%s", member.id)
    return plaintext


def consume_student_token(session: Session, *, token: str) -> ConsumedStudentToken:
    """
    Validate a magic-link token, mark it consumed, and mint JWTs.
    Works for both 'activation' and 'login' purposes.

    On activation: flips status from 'pending' to 'active'.
    On login: no status change (already active).
    """
    token = token.strip()
    if not token:
        raise InvalidStudentToken("Empty token.")

    # The token names its own row, so only one Argon2 check is needed.
    head = token.removeprefix(TOKEN_PREFIX).partition(".")[0]
    try:
        token_id = uuid.UUID(hex=head)
    except ValueError:
        raise InvalidStudentToken("Invalid or expired token.")

    # RLS: resolve the tenant from the token's own row id first.
    from sqlalchemy import text
    from app.core.database import set_tenant

    uid = session.execute(
        text("SELECT tenant_for_token(:i)"), {"i": token_id}
    ).scalar()
    if uid is not None:
        set_tenant(session, uid)

    # Lock the row so two simultaneous requests cannot both succeed.
    now = datetime.now(timezone.utc)
    matched = session.execute(
        select(StudentAuthToken)
        .where(
            StudentAuthToken.id == token_id,
            StudentAuthToken.consumed_at.is_(None),
            StudentAuthToken.expires_at > now,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if matched is None or not security.verify_secret(token, matched.token_hash):
        raise InvalidStudentToken("Invalid or expired token.")

    member = session.get(UniversityMember, matched.member_id)
    if member is None:
        raise InvalidStudentToken("Member not found.")
    if member.role != "student":
        raise InvalidStudentToken("Not a student account.")
    if member.status == "revoked":
        raise InvalidStudentToken("Account is revoked.")
    if member.status == "pending" and matched.purpose == "login":
        # Login links are for active students only.
        raise InvalidStudentToken("Account is not active.")

    # Consume BEFORE issuing tokens (same discipline as admin codes).
    matched.consumed_at = now

    if member.status == "pending" and matched.purpose == "activation":
        member.status = "active"

    from app.models.membership import AdminSession  # reuse the sessions table

    # Latest login wins. The lock makes simultaneous logins take turns.
    session.execute(
        select(UniversityMember.id)
        .where(UniversityMember.id == member.id)
        .with_for_update(key_share=True)
    )
    removed = session.execute(
        delete(AdminSession)
        .where(AdminSession.member_id == member.id)
        .returning(AdminSession.expires_at)
    ).scalars().all()
    session_id = uuid.uuid4()

    access_token = security.sign_access_token(
        session_id=str(session_id),
        member_id=str(member.id),
        university_id=str(member.university_id),
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )

    _raw, prefixed = security.generate_refresh_token(session_id)
    session.add(AdminSession(
        id=session_id,
        member_id=member.id,
        token_hash=security.hash_secret(prefixed),
        device_label=None,
        last_used_at=now,
        expires_at=now + timedelta(days=settings.LU_JWT_REFRESH_TTL_DAYS),
    ))
    session.flush()

    logger.info("Consumed %s token for member=%s", matched.purpose, member.id)

    return ConsumedStudentToken(
        access_token=access_token,
        refresh_token=prefixed,
        expires_in=settings.LU_JWT_ACCESS_TTL_MINUTES * 60,
        member=member,
        replaced_session=any(expiry > now for expiry in removed),
    )
