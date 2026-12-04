"""POST /elections/{election_id}/vote — students cast an encrypted ballot."""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentStudent, get_current_student
from app.services import ballot_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/elections", tags=["voting"])


class CastVoteRequest(BaseModel):
    choices: dict[UUID, UUID]  # position_id -> candidate_id


class CastVoteResponse(BaseModel):
    receipt: str
    message: str


@router.post(
    "/{election_id}/vote",
    response_model=CastVoteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Cast an encrypted ballot",
)
def cast_vote_route(
    election_id: UUID,
    body: CastVoteRequest,
    student: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> CastVoteResponse:
    try:
        receipt = ballot_service.cast_vote(
            db,
            election_id=election_id,
            university_id=student.university_id,
            member_id=student.id,
            choices=body.choices,
        )
        db.commit()
    except ballot_service.VoteError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.code, "message": str(exc)},
        )
    except Exception:
        db.rollback()
        logger.exception("cast_vote failed unexpectedly")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Unexpected error."},
        )
    return CastVoteResponse(
        receipt=receipt,
        message="Vote recorded. Keep this receipt; it is shown only once.",
    )
