"""
Pydantic schemas for authentication endpoints.

These models are the only contract between the outside world and the
auth service. FastAPI uses them for automatic request parsing,
validation, and OpenAPI documentation. Invalid input is rejected
with 422 before any business logic runs.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


# ======================================================================
# Request schemas
# ======================================================================

class IssueCodeRequest(BaseModel):
    """
    Request body for POST /auth/issue-code.

    Founding admin invites a sub-admin by email. Sub-admins cannot
    call this endpoint. The service layer enforces that the caller
    is an authenticated founding admin of the university they are
    inviting to.
    """
    email: EmailStr = Field(
        ...,
        description="Email address of the admin being invited.",
    )
    full_name: str = Field(
        ...,
        min_length=2,
        max_length=200,
        description="Full name of the admin being invited.",
    )


class ConsumeCodeRequest(BaseModel):
    """
    Request body for POST /auth/consume-code.

    Used both by founding admins (first login, code from LU INFINIT)
    and by sub-admins (code from founding admin). Same body either way;
    the service layer figures out which case applies based on the
    matching university_members row.
    """
    email: EmailStr = Field(..., description="Email address that received the code.")
    code: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description=(
            "The one-time code. Either the raw 8-character form or the "
            "display form (e.g. 'LU-A1B2-C3D4'). The service normalises."
        ),
    )


class RefreshRequest(BaseModel):
    """
    Request body for POST /auth/refresh.

    The client sends the refresh token they received from
    /auth/consume-code. The server verifies its hash against the
    admin_sessions row and returns a fresh access token if valid.
    """
    refresh_token: str = Field(
        ...,
        min_length=1,
        max_length=200,
        description="The refresh token (prefixed 'lu_rt_...').",
    )


class RevokeAllRequest(BaseModel):
    """
    Request body for POST /auth/revoke-all.

    A founding admin can revoke any admin in their own university.
    LU INFINIT (Milestone 9) can revoke any founding admin. The
    service layer enforces the permission rules based on the caller's
    role and founding status.
    """
    member_id: UUID = Field(
        ...,
        description="UUID of the university_members row to revoke.",
    )


# ======================================================================
# Response schemas
# ======================================================================

class MemberPublic(BaseModel):
    """
    The subset of a university_members row safe to send to the client.

    NEVER includes national_id_hash, admission_number, or any other
    sensitive field. Use this schema anywhere a member is returned.
    """
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    university_id: UUID
    email: str
    full_name: str
    role: Literal["admin", "student"]
    status: Literal["pending", "active", "revoked"]
    is_founding_admin: bool


class IssueCodeResponse(BaseModel):
    """
    Response to /auth/issue-code. Deliberately does NOT include the
    code — the code goes to the target's email, not to the caller.
    """
    member_id: UUID
    email: str
    delivered: bool
    delivery_mode: Literal["resend", "dev_log"] = Field(
        ...,
        description=(
            "How the email was delivered: 'resend' for real delivery, "
            "'dev_log' when RESEND_API_KEY is not configured (dev mode)."
        ),
    )
    expires_at: datetime


class TokenPair(BaseModel):
    """
    Access and refresh tokens. Returned by /auth/consume-code and
    /auth/refresh (refresh returns only access_token, as a different
    schema — see TokenRefreshResponse).
    """
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = Field(..., description="Access token TTL, in seconds.")


class ConsumeCodeResponse(TokenPair):
    """
    Response to /auth/consume-code. Includes the caller's public
    member profile so the frontend can render the dashboard without
    an extra round-trip.
    """
    member: MemberPublic


class TokenRefreshResponse(BaseModel):
    """
    Response to /auth/refresh. Only issues a new access token — the
    refresh token itself is not rotated in this milestone. Rotation
    can be added later as a hardening step.
    """
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int


class RevokeAllResponse(BaseModel):
    """
    Response to /auth/revoke-all. Confirms the action without leaking
    sensitive details.
    """
    revoked_member_id: UUID
    sessions_revoked: int = Field(
        ...,
        ge=0,
        description="Number of active sessions invalidated.",
    )
    member_status: Literal["revoked"]

# ======================================================================
# Student authentication schemas
# ======================================================================

class StudentActivateRequest(BaseModel):
    token: str = Field(
        ...,
        min_length=10,
        max_length=200,
        description="The magic link token received by email.",
    )


class StudentActivateResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    member: MemberPublic


class StudentLoginRequest(BaseModel):
    """Request body for POST /auth/student/login (ask for a new magic link)."""
    email: EmailStr = Field(..., description="The student's registered email.")
    university_slug: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Slug of the student's university.",
    )


class StudentLoginResponse(BaseModel):
    """Always the same message, so the endpoint cannot be used to find accounts."""
    message: str
