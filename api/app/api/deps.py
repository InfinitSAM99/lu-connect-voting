"""
FastAPI dependencies for authentication and authorization.

`get_current_member` is the single auth dependency every protected
route uses. It does three things in order:

  1. Extracts the bearer access token from the Authorization header.
  2. Verifies the JWT (signature, issuer, audience, expiry).
  3. Loads the university_members row and checks status='active'.

If any step fails, raises HTTPException 401. The route never sees an
unauthenticated request.

Why we ALSO check status='active' on every request even though the
access token was already valid when issued:

- Access tokens live up to 15 minutes.
- If a founding admin revokes a sub-admin, that sub-admin's access
  token is still cryptographically valid until its natural expiry.
- The status check is the ONLY thing that kills their access
  immediately.
- 15 min is short enough that an attacker with a leaked token can't
  do much damage; but 0 seconds is better than 15 min, and the cost
  of this check is one indexed SELECT per request.

The middleware does NOT re-verify the member's university_id matches
anything — that scoping is the route's job. This dependency's only
guarantee is: the caller is a live admin of the university_id in
their token.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.core import security
from app.models.membership import UniversityMember


# ======================================================================
# Current member object yielded to routes
# ======================================================================

@dataclass(frozen=True)
class CurrentMember:
    """
    The authenticated caller. Contains the same fields as the JWT
    claims plus a few DB-sourced ones (email, full_name) so route
    handlers don't need a second query.
    """
    id: UUID
    university_id: UUID
    email: str
    full_name: str
    role: str  # "admin" (students use a different endpoint family)
    is_founding_admin: bool


# ======================================================================
# Dependency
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


def get_current_member(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> CurrentMember:
    """
    FastAPI dependency. Returns the authenticated CurrentMember.
    Raises 401 on any failure.
    """
    token = _extract_bearer(authorization)

    try:
        claims = security.verify_access_token(token)
    except jwt.PyJWTError:
        # Any JWT failure (expired, invalid signature, wrong audience,
        # wrong issuer, malformed) becomes the same 401. We do not
        # distinguish in the response because doing so would leak
        # whether a token was "once valid but expired" versus "never
        # valid" — not helpful to legitimate clients, only to attackers.
        raise _UNAUTHORIZED

    try:
        member_id = UUID(claims["sub"])
        university_id = UUID(claims["university_id"])
    except (KeyError, ValueError, TypeError):
        raise _UNAUTHORIZED

    member = db.get(UniversityMember, member_id)
    if member is None:
        raise _UNAUTHORIZED
    if member.status != "active":
        raise _UNAUTHORIZED
    if member.university_id != university_id:
        # Token claims don't match DB — refuse.
        raise _UNAUTHORIZED
    if member.role != "admin":
        # This dependency is for the admin app. Students will use a
        # different dependency in Milestone 3 that checks role='student'.
        raise _UNAUTHORIZED

    return CurrentMember(
        id=member.id,
        university_id=member.university_id,
        email=member.email,
        full_name=member.full_name,
        role=member.role,
        is_founding_admin=member.is_founding_admin,
    )


def require_admin(
    member: CurrentMember = Depends(get_current_member),
) -> CurrentMember:
    """
    Strict dependency: only admins can proceed. Non-admin roles
    (like students) get 403.
    """
    if member.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "forbidden", "message": "Admin privileges required."},
        )
    return member
