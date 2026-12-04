"""
FastAPI dependencies for authentication and authorization.

`get_current_member` (admins) and `get_current_student` (students) are
the auth dependencies protected routes use. Both run the same checks
through one shared helper, `_authenticate`, in this order:

  1. Extract the bearer access token from the Authorization header.
  2. Verify the JWT (signature, issuer, audience, expiry).
  3. Load the university_members row and check status='active'.
  4. Check the token's university_id matches the row.
  5. Check the DB row's role equals the role the dependency expects.

Any failure raises HTTP 401. The route never sees an unauthenticated
request.

Why status='active' is checked on every request:
- Access tokens live up to 15 minutes.
- A revoked member's token stays cryptographically valid until expiry.
- The status check is the ONLY thing that kills access immediately.

Why the role comes from the DB row, not the JWT:
- Admin and student tokens share one audience, so the audience cannot
  tell them apart. The DB row is the source of truth.

Scoping to a university is the route's job. These dependencies only
guarantee the caller is a live member of the university_id in their
token, with the expected role.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.core import security
from app.models.membership import AdminSession, UniversityMember
from app.core.database import set_tenant


# ======================================================================
# Objects yielded to routes
# ======================================================================

@dataclass(frozen=True)
class CurrentMember:
    """The authenticated admin caller."""
    id: UUID
    university_id: UUID
    email: str
    full_name: str
    role: str  # always "admin" for this dependency
    is_founding_admin: bool


@dataclass(frozen=True)
class CurrentStudent:
    """
    The authenticated student caller. Never includes id_number_hash.
    """
    id: UUID
    university_id: UUID
    email: str
    full_name: str
    admission_number: str | None
    course: str | None
    profile_picture_url: str | None


# ======================================================================
# Shared authentication
# ======================================================================

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail={
        "error": "unauthorized",
        "message": "Authentication required.",
    },
    headers={"WWW-Authenticate": "Bearer"},
)


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        raise _UNAUTHORIZED
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise _UNAUTHORIZED
    return parts[1]


def _authenticate(
    authorization: str | None,
    db: Session,
    expected_role: str,
) -> UniversityMember:
    """
    Shared checks for every protected dependency. Returns the live
    UniversityMember row, or raises 401.
    """
    token = _extract_bearer(authorization)

    try:
        claims = security.verify_access_token(token)
    except jwt.PyJWTError:
        # Any JWT failure becomes the same 401. We do not distinguish
        # expired from never-valid: that would only help attackers.
        raise _UNAUTHORIZED

    try:
        member_id = UUID(claims["sub"])
        university_id = UUID(claims["university_id"])
    except (KeyError, ValueError, TypeError):
        raise _UNAUTHORIZED

    set_tenant(db, university_id)
    member = db.get(UniversityMember, member_id)
    if member is None:
        raise _UNAUTHORIZED
    if member.status != "active":
        raise _UNAUTHORIZED
    if member.university_id != university_id:
        # Token claims don't match DB: refuse.
        raise _UNAUTHORIZED
    if member.role != expected_role:
        raise _UNAUTHORIZED
    if expected_role == "student":
        # A newer login deletes this row, which blocks the old device.
        try:
            session_id = UUID(claims["sid"])
        except (KeyError, ValueError, TypeError):
            raise _UNAUTHORIZED
        row = db.get(AdminSession, session_id)
        if (row is None or row.member_id != member.id
                or row.expires_at <= datetime.now(timezone.utc)):
            raise _UNAUTHORIZED

    return member


# ======================================================================
# Dependencies
# ======================================================================

def get_current_member(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> CurrentMember:
    """Authenticated admin. Raises 401 on any failure."""
    member = _authenticate(authorization, db, "admin")
    return CurrentMember(
        id=member.id,
        university_id=member.university_id,
        email=member.email,
        full_name=member.full_name,
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )


def get_current_student(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> CurrentStudent:
    """Authenticated, active student. Raises 401 on any failure."""
    member = _authenticate(authorization, db, "student")
    return CurrentStudent(
        id=member.id,
        university_id=member.university_id,
        email=member.email,
        full_name=member.full_name,
        admission_number=member.admission_number,
        course=member.course,
        profile_picture_url=member.profile_picture_url,
    )


def require_admin(
    member: CurrentMember = Depends(get_current_member),
) -> CurrentMember:
    """
    Strict dependency: only admins can proceed. Kept unchanged for
    existing routes.
    """
    if member.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Admin privileges required."},
        )
    return member
