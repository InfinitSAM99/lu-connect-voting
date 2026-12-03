"""
Student authentication endpoints.

Currently exposes only:
  POST /auth/student/activate  — consume a magic link token

Later:
  POST /auth/student/login     — request a new magic link
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.schemas.auth import (
    MemberPublic,
    StudentActivateRequest,
    StudentActivateResponse,
)
from app.services import student_auth_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/student", tags=["student-auth"])


@router.post(
    "/activate",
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

    return StudentActivateResponse(
        access_token=result.access_token,
        refresh_token=result.refresh_token,
        token_type="Bearer",
        expires_in=result.expires_in,
        member=MemberPublic.model_validate(result.member),
    )
