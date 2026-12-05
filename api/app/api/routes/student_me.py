"""
Student self-service: read and update the caller's own profile.

  GET   /students/me
  PATCH /students/me   (course, profile_picture_url only)
  GET   /students/me/elections                 own university's elections
  GET   /students/me/elections/{election_id}   ballot view (approved candidates)
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentStudent, get_current_student
from app.models.election import (
    Candidate,
    Election,
    ElectionPosition,
    University,
)
from app.models.voting import VoterParticipation
from app.models.membership import UniversityMember
from app.schemas.student_elections import (
    BallotCandidate,
    BallotPosition,
    StudentElectionDetail,
    StudentElectionSummary,
)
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


# ----------------------------------------------------------------------
# Elections as a student sees them
# ----------------------------------------------------------------------

# Students never see drafts, nominations or archived elections here.
_VISIBLE_STATUSES = ("scheduled", "voting", "closed", "certified")


def _summary(election: Election, voted: bool, now: datetime) -> dict:
    window_open = (
        (election.starts_at is None or election.starts_at <= now)
        and (election.ends_at is None or now < election.ends_at)
    )
    return dict(
        id=election.id,
        name=election.name,
        description=election.description,
        status=election.status,
        starts_at=election.starts_at,
        ends_at=election.ends_at,
        has_voted=voted,
        can_vote=(election.status == "voting" and window_open and not voted),
    )


def _has_voted(db: Session, election_id: UUID, member_id: UUID) -> bool:
    return db.execute(
        select(VoterParticipation.election_id).where(
            VoterParticipation.election_id == election_id,
            VoterParticipation.member_id == member_id,
        )
    ).first() is not None


@router.get(
    "/me/elections",
    response_model=list[StudentElectionSummary],
    summary="Elections of the signed-in student's university",
)
def list_my_elections(
    caller: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> list[StudentElectionSummary]:
    now = db.execute(select(func.now())).scalar_one()
    elections = db.scalars(
        select(Election)
        .where(
            Election.university_id == caller.university_id,
            Election.status.in_(_VISIBLE_STATUSES),
        )
        .order_by(Election.starts_at.desc().nulls_last(),
                  Election.created_at.desc())
    ).all()
    voted = set(db.scalars(
        select(VoterParticipation.election_id).where(
            VoterParticipation.member_id == caller.id)
    ).all())
    return [
        StudentElectionSummary(**_summary(e, e.id in voted, now))
        for e in elections
    ]


@router.get(
    "/me/elections/{election_id}",
    response_model=StudentElectionDetail,
    summary="Ballot view: positions and approved candidates",
)
def get_my_election(
    election_id: UUID,
    caller: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> StudentElectionDetail:
    election = db.scalars(
        select(Election).where(
            Election.id == election_id,
            Election.university_id == caller.university_id,
            Election.status.in_(_VISIBLE_STATUSES),
        )
    ).first()
    if election is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": "Election not found."},
        )
    now = db.execute(select(func.now())).scalar_one()
    positions = db.scalars(
        select(ElectionPosition)
        .where(ElectionPosition.election_id == election.id)
        .order_by(ElectionPosition.display_order)
    ).all()
    candidates = db.scalars(
        select(Candidate)
        .where(
            Candidate.position_id.in_([p.id for p in positions]),
            Candidate.status == "approved",
        )
        .order_by(Candidate.candidate_number)
    ).all() if positions else []
    by_position: dict[UUID, list[BallotCandidate]] = {p.id: [] for p in positions}
    for c in candidates:
        by_position[c.position_id].append(BallotCandidate(
            id=c.id, candidate_number=c.candidate_number,
            full_name=c.full_name, manifesto=c.manifesto, photo_url=c.photo_url,
        ))
    return StudentElectionDetail(
        **_summary(election, _has_voted(db, election.id, caller.id), now),
        positions=[
            BallotPosition(
                id=p.id, title=p.title, description=p.description,
                display_order=p.display_order, is_required=p.is_required,
                candidates=by_position[p.id],
            )
            for p in positions
        ],
    )
