"""POST /elections/{election_id}/vote — students cast an encrypted ballot."""
from __future__ import annotations

import base64
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentStudent, get_current_student
from app.core.config import settings
from app.services import ballot_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/elections", tags=["voting"])


class CastVoteRequest(BaseModel):
    choices: dict[UUID, UUID]  # position_id -> candidate_id


class SealedVoteRequest(BaseModel):
    # base64 of the sealed ballot (see app/core/ballot_format.py)
    ballot: str = Field(min_length=1, max_length=400_000)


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
    if not settings.LU_ALLOW_SERVER_SEALING:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={"error": "server_sealing_disabled",
                    "message": "Seal the ballot on the phone: POST /vote/sealed."},
        )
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


@router.post(
    "/{election_id}/vote/sealed",
    response_model=CastVoteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Cast a ballot that the phone has already sealed",
)
def cast_sealed_vote_route(
    election_id: UUID,
    body: SealedVoteRequest,
    student: CurrentStudent = Depends(get_current_student),
    db: Session = Depends(get_db),
) -> CastVoteResponse:
    try:
        blob = base64.b64decode(body.ballot, validate=True)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error": "invalid_ballot", "message": "Ballot must be base64."},
        )
    try:
        receipt = ballot_service.cast_sealed_vote(
            db,
            election_id=election_id,
            university_id=student.university_id,
            member_id=student.id,
            blob=blob,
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
        logger.exception("cast_sealed_vote failed unexpectedly")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Unexpected error."},
        )
    return CastVoteResponse(
        receipt=receipt,
        message="Vote recorded. Keep this receipt; it is shown only once.",
    )
