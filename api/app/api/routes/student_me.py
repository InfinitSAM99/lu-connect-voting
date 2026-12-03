"""
Student self-service: read and update the caller's own profile.

  GET   /students/me
  PATCH /students/me   (course, profile_picture_url only)
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentStudent, get_current_student
from app.models.election import University
from app.models.membership import UniversityMember
from app.schemas.student_profile import StudentProfile, StudentProfileUpdate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/students", tags=["student-profile"])


def _university_name(db: Session, university_id: UUID) -> str:
    university = db.get(University, university_id)
    return university.name if university else ""


@router.get(
    "/me",
    response_model=StudentProfile,
    summary="Get the signed-in student's profile",
)
def get_my_profile(
    caller: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> StudentProfile:
    return StudentProfile(
        id=caller.id,
        university_id=caller.university_id,
        university_name=_university_name(db, caller.university_id),
        email=caller.email,
        full_name=caller.full_name,
        admission_number=caller.admission_number,
        course=caller.course,
        profile_picture_url=caller.profile_picture_url,
    )


@router.patch(
    "/me",
    response_model=StudentProfile,
    summary="Update the signed-in student's course or picture",
)
def update_my_profile(
    body: StudentProfileUpdate,
    caller: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> StudentProfile:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "no_changes",
                "message": "Provide course and/or profile_picture_url.",
            },
        )

    try:
        member = db.get(UniversityMember, caller.id)
        for field, value in changes.items():
            setattr(member, field, value)
        member.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(member)
    except Exception:
        db.rollback()
        logger.exception("Student profile update failed unexpectedly")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Unexpected error."},
        )

    return StudentProfile(
        id=member.id,
        university_id=member.university_id,
        university_name=_university_name(db, member.university_id),
        email=member.email,
        full_name=member.full_name,
        admission_number=member.admission_number,
        course=member.course,
        profile_picture_url=member.profile_picture_url,
    )
