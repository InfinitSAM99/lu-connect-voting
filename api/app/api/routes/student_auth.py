"""
Student authentication endpoints.

Exposes:
  POST /auth/student/activate  — consume a magic link token
  POST /auth/student/login     — request a new magic link
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import text
from app.core.database import set_tenant
from sqlalchemy.orm import Session

from app.api.database import get_db
from datetime import timedelta

from sqlalchemy import func, select

from app.models.election import University
from app.models.membership import UniversityMember
from app.models.student_auth import StudentAuthToken
from app.schemas.auth import (
    MemberPublic,
    StudentActivateRequest,
    StudentActivateResponse,
    StudentLoginRequest,
    StudentLoginResponse,
)
from app.services import student_auth_service
from app.services.rate_limit_service import rate_limit
from app.services.email_service import (
    EmailDeliveryError,
    send_new_login_notice,
    send_student_magic_link,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/student", tags=["student-auth"])


@router.post(
    "/activate",
    dependencies=[Depends(rate_limit("student_activate", 10, 60))],
    response_model=StudentActivateResponse,
    summary="Activate a student account via magic link token",
    description=(
        "The student clicks the activation link in their email. The frontend "
        "extracts the token from the URL and submits it here. On success, the "
        "student's account flips from 'pending' to 'active' and they receive "
        "JWT access + refresh tokens."
    ),
)
def student_activate_route(
    body: StudentActivateRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> StudentActivateResponse:
    try:
        result = student_auth_service.consume_student_token(
            db, token=body.token
        )
        db.commit()
    except student_auth_service.InvalidStudentToken as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": "invalid_token", "message": str(exc)},
        )
    except student_auth_service.StudentAuthError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "student_auth_error", "message": str(exc)},
        )
    except Exception:
        db.rollback()
        logger.exception("Student activation failed unexpectedly")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Unexpected error."},
        )

    if result.replaced_session:
        background_tasks.add_task(
            send_new_login_notice, to_email=result.member.email)

    return StudentActivateResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        token_type="Bearer",
        expires_in=result.expires_in,
        member=MemberPublic.model_validate(result.member),
    )


# ======================================================================
# POST /auth/student/login — request a new magic link
# ======================================================================

LOGIN_COOLDOWN_SECONDS = 60

_LOGIN_MESSAGE = (
    "If that account exists, a login link has been sent to its email."
)


@router.post(
    "/login",
    dependencies=[Depends(rate_limit("student_login", 5, 600))],
    response_model=StudentLoginResponse,
    summary="Request a new login link",
    description=(
        "Always returns the same 200 response, whether or not the student "
        "exists, so the endpoint cannot be used to discover accounts. A link "
        "is only emailed to an ACTIVE student, at most once per "
        f"{LOGIN_COOLDOWN_SECONDS} seconds. The student then submits the "
        "token to /auth/student/activate, which also accepts login tokens."
    ),
)
def student_login_route(
    body: StudentLoginRequest,
    db: Session = Depends(get_db),
) -> StudentLoginResponse:
    email = str(body.email).lower()
    slug = body.university_slug.strip()

    try:
        uid = db.execute(
            text("SELECT tenant_for_slug(:s)"), {"s": slug}
        ).scalar()
        if uid is not None:
            set_tenant(db, uid)
        member = db.execute(
            select(UniversityMember)
            .join(University, University.id == UniversityMember.university_id)
            .where(
                University.slug == slug,
                UniversityMember.email == email,
                UniversityMember.role == "student",
                UniversityMember.status == "active",
            )
        ).scalars().first()

        if member is not None:
            recent = db.execute(
                select(func.count())
                .select_from(StudentAuthToken)
                .where(
                    StudentAuthToken.member_id == member.id,
                    StudentAuthToken.purpose == "login",
                    StudentAuthToken.created_at
                    > func.now() - timedelta(seconds=LOGIN_COOLDOWN_SECONDS),
                )
            ).scalar_one()

            if recent == 0:
                token = student_auth_service.issue_login_token(
                    db, member_id=member.id
                )
                send_student_magic_link(
                    to_email=member.email, token=token, purpose="login"
                )
                db.commit()
            else:
                logger.info("Login link cooldown active for member=%s", member.id)
    except EmailDeliveryError:
        db.rollback()
        logger.error("Student login email failed; token discarded")
    except Exception:
        db.rollback()
        logger.exception("Student login request failed unexpectedly")

    # Same response on every path, so account existence is not revealed.
    return StudentLoginResponse(message=_LOGIN_MESSAGE)
