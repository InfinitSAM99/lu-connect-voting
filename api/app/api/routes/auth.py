"""
Authentication routes.

Public:
  POST /auth/consume-code  — exchange one-time code for tokens
  POST /auth/refresh       — exchange refresh token for new access token

Protected (require bearer access token):
  POST /auth/issue-code    — founding admin invites a sub-admin
  POST /auth/revoke-all    — founding admin revokes another admin

The router translates every auth-service exception into a specific
HTTP status and structured error body. It commits on success, rolls
back on any exception. It never lets a raw Python exception reach
the client.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from app.services.rate_limit_service import rate_limit
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, get_current_member
from app.schemas.auth import (
    ConsumeCodeRequest,
    ConsumeCodeResponse,
    IssueCodeRequest,
    IssueCodeResponse,
    MemberPublic,
    RefreshRequest,
    RevokeAllRequest,
    RevokeAllResponse,
    TokenRefreshResponse,
)
from app.services import audit_log_service, auth_service
from app.services.email_service import EmailDeliveryError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


# ======================================================================
# Error mapping
# ======================================================================

def _http_from_auth_error(exc: auth_service.AuthError) -> HTTPException:
    """
    Map auth-service exceptions to HTTP responses.

    Codes are stable strings clients can branch on without parsing
    English messages.
    """
    if isinstance(exc, auth_service.CodeExpired):
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "code_expired", "message": str(exc)},
        )
    if isinstance(exc, auth_service.InvalidCode):
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_code", "message": str(exc)},
        )
    if isinstance(exc, auth_service.InvalidRefreshToken):
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_refresh_token", "message": str(exc)},
        )
    if isinstance(exc, auth_service.PermissionDenied):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"error": "permission_denied", "message": str(exc)},
        )
    if isinstance(exc, auth_service.AdminCapReached):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "admin_cap_reached", "message": str(exc)},
        )
    # Should never happen — every AuthError subclass has a mapping
    # above. If it does, log it loudly and return 500.
    logger.error("Unmapped auth error: %s", type(exc).__name__)
    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={"error": "internal_error", "message": "Unexpected error."},
    )


# ======================================================================
# Public endpoints
# ======================================================================

@router.post(
    "/consume-code",
    dependencies=[Depends(rate_limit("admin_consume_code", 5, 600))],
    response_model=ConsumeCodeResponse,
    summary="Exchange a one-time code for access + refresh tokens",
    description=(
        "The user has received an admin code by email. Submit the email "
        "address and the code (either raw or display form). On success, "
        "receives an access token, a refresh token, and the caller's "
        "public member profile."
    ),
)
def consume_code_route(
    body: ConsumeCodeRequest,
    db: Session = Depends(get_db),
) -> ConsumeCodeResponse:
    try:
        result = auth_service.consume_code(
            db, email=body.email, code=body.code
        )
        db.commit()
    except auth_service.AuthError as exc:
        db.rollback()
        raise _http_from_auth_error(exc)
    except Exception:
        db.rollback()
        raise

    return ConsumeCodeResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        token_type="Bearer",
        expires_in=result.expires_in,
        member=MemberPublic.model_validate(result.member),
    )


@router.post(
    "/refresh",
    dependencies=[Depends(rate_limit("refresh", 30, 60))],
    response_model=TokenRefreshResponse,
    summary="Exchange a refresh token for a new access token",
    description=(
        "The client holds a refresh token from a previous consume-code "
        "or refresh call. Submitting it here returns a fresh access "
        "token. The refresh token itself is not rotated in this "
        "milestone; it expires after 30 days of inactivity."
    ),
)
def refresh_route(
    body: RefreshRequest,
    db: Session = Depends(get_db),
) -> TokenRefreshResponse:
    try:
        new_access = auth_service.refresh_access_token(
            db, refresh_token=body.refresh_token
        )
        db.commit()
    except auth_service.AuthError as exc:
        db.rollback()
        raise _http_from_auth_error(exc)
    except Exception:
        db.rollback()
        raise

    return TokenRefreshResponse(
        access_token=new_access,
        token_type="Bearer",
        expires_in=15 * 60,  # keep in sync with settings.LU_JWT_ACCESS_TTL_MINUTES
    )


# ======================================================================
# Protected endpoints
# ======================================================================

@router.post(
    "/issue-code",
    response_model=IssueCodeResponse,
    summary="Founding admin: invite a sub-admin",
    description=(
        "Only the founding admin of a university can call this. Creates "
        "a pending admin member (or reuses a revoked one), issues a "
        "single-use code, emails it, and returns the delivery status. "
        "Enforces the 15-admin cap."
    ),
)
def issue_code_route(
    body: IssueCodeRequest,
    caller: CurrentMember = Depends(get_current_member),
    db: Session = Depends(get_db),
) -> IssueCodeResponse:
    try:
        result = auth_service.issue_code_for_sub_admin(
            db,
            caller_member_id=caller.id,
            target_email=body.email,
            target_full_name=body.full_name,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            action="admin.invited",
            detail={"member_id": str(result.member_id),
                    "delivered": bool(result.delivered)})
        db.commit()
    except auth_service.AuthError as exc:
        db.rollback()
        raise _http_from_auth_error(exc)
    except EmailDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "error": "email_delivery_failed",
                "message": str(exc),
            },
        )
    except Exception:
        db.rollback()
        raise

    return IssueCodeResponse(
        member_id=result.member_id,
        email=result.email,
        delivered=result.delivered,
        delivery_mode=result.delivery_mode,
        expires_at=result.expires_at,
    )


@router.post(
    "/revoke-all",
    response_model=RevokeAllResponse,
    summary="Founding admin: revoke another admin",
    description=(
        "Founding admin revokes a sub-admin. All their sessions are "
        "expired immediately and their status becomes 'revoked'. They "
        "can be re-invited later (issue-code will reuse the row)."
    ),
)
def revoke_all_route(
    body: RevokeAllRequest,
    caller: CurrentMember = Depends(get_current_member),
    db: Session = Depends(get_db),
) -> RevokeAllResponse:
    try:
        revoked = auth_service.revoke_all_sessions(
            db,
            caller_member_id=caller.id,
            target_member_id=body.member_id,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            action="admin.revoked",
            detail={"member_id": str(body.member_id),
                    "sessions_revoked": revoked})
        db.commit()
    except auth_service.AuthError as exc:
        db.rollback()
        raise _http_from_auth_error(exc)
    except Exception:
        db.rollback()
        raise

    return RevokeAllResponse(
        revoked_member_id=body.member_id,
        sessions_revoked=revoked,
        member_status="revoked",
    )
