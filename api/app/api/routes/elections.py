"""
Election management endpoints.

All routes require an authenticated admin. Every query is scoped
to the caller's university — an admin from University A can never
see or modify University B's elections.
"""
from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.models.election import Election, ElectionPosition
from app.schemas.election import (
    ElectionCreateRequest,
    ElectionDetailResponse,
    ElectionPublic,
    ElectionUpdateStatusRequest,
    PositionCreateRequest,
    PositionPublic,
)
from app.services import audit_log_service, election_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/elections", tags=["elections"])


def _http_from_election_error(exc: election_service.ElectionError) -> HTTPException:
    if isinstance(exc, election_service.ElectionNotFound):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": str(exc)},
        )
    if isinstance(exc, election_service.InvalidStatusTransition):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "invalid_transition", "message": str(exc)},
        )
    if isinstance(exc, election_service.ElectionLocked):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "election_locked", "message": str(exc)},
        )
    if isinstance(exc, election_service.ElectionNotReady):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "election_not_ready", "message": str(exc)},
        )
    if isinstance(exc, election_service.InvalidElectionDates):
        return HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_dates", "message": str(exc)},
        )
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"error": "election_error", "message": str(exc)},
    )


@router.post(
    "",
    response_model=ElectionPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new election",
)
def create_election_route(
    body: ElectionCreateRequest,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ElectionPublic:
    try:
        election = election_service.create_election(
            db, university_id=caller.university_id, data=body
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            election_id=election.id, action="election.created",
            detail={"name": election.name})
        db.commit()
    except election_service.ElectionError as exc:
        db.rollback()
        raise _http_from_election_error(exc)
    except Exception:
        db.rollback()
        logger.exception("create_election failed")
        raise HTTPException(500, detail={"error": "internal_error", "message": "Unexpected error."})

    return ElectionPublic.model_validate(election)


@router.get(
    "",
    response_model=list[ElectionPublic],
    summary="List all elections for the caller's university",
)
def list_elections_route(
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[ElectionPublic]:
    elections = db.execute(
        select(Election)
        .where(Election.university_id == caller.university_id)
        .order_by(Election.created_at.desc())
    ).scalars().all()
    return [ElectionPublic.model_validate(e) for e in elections]


@router.get(
    "/{election_id}",
    response_model=ElectionDetailResponse,
    summary="Get an election with all its positions",
)
def get_election_route(
    election_id: uuid.UUID,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ElectionDetailResponse:
    election = db.execute(
        select(Election).where(
            Election.id == election_id,
            Election.university_id == caller.university_id,
        )
    ).scalar_one_or_none()
    if election is None:
        raise HTTPException(404, detail={"error": "not_found", "message": "Election not found."})

    positions = db.execute(
        select(ElectionPosition)
        .where(ElectionPosition.election_id == election.id)
        .order_by(ElectionPosition.display_order)
    ).scalars().all()

    return ElectionDetailResponse(
        **ElectionPublic.model_validate(election).model_dump(),
        positions=[PositionPublic.model_validate(p) for p in positions],
    )


@router.post(
    "/{election_id}/positions",
    response_model=PositionPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Add a position to a draft election",
)
def add_position_route(
    election_id: uuid.UUID,
    body: PositionCreateRequest,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PositionPublic:
    try:
        position = election_service.add_position(
            db,
            election_id=election_id,
            university_id=caller.university_id,
            data=body,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            election_id=election_id, action="position.added",
            detail={"position_id": str(position.id), "title": position.title})
        db.commit()
    except election_service.ElectionError as exc:
        db.rollback()
        raise _http_from_election_error(exc)
    except Exception:
        db.rollback()
        logger.exception("add_position failed")
        raise HTTPException(500, detail={"error": "internal_error", "message": "Unexpected error."})

    return PositionPublic.model_validate(position)


@router.patch(
    "/{election_id}/status",
    response_model=ElectionPublic,
    summary="Transition an election to a new status",
)
def update_status_route(
    election_id: uuid.UUID,
    body: ElectionUpdateStatusRequest,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ElectionPublic:
    try:
        election = election_service.update_election_status(
            db,
            election_id=election_id,
            university_id=caller.university_id,
            new_status=body.status,
            actor_id=caller.id,
        )
        db.commit()
    except election_service.ElectionError as exc:
        db.rollback()
        raise _http_from_election_error(exc)
    except Exception:
        db.rollback()
        logger.exception("update_status failed")
        raise HTTPException(500, detail={"error": "internal_error", "message": "Unexpected error."})

    return ElectionPublic.model_validate(election)


# ----------------------------------------------------------------------
# Election key (public half only)
# ----------------------------------------------------------------------
from pydantic import BaseModel

from app.services import election_key_service


class KeyUploadRequest(BaseModel):
    public_key: str
    # From public.json of the key ceremony. Both or neither.
    ceremony: str | None = None
    trustee_signing_keys: dict[str, str] | None = None


class KeyVerifyRequest(BaseModel):
    answer: str


def _key_action(db: Session, caller: CurrentMember, action, *, election_id=None,
                audit_event=None):
    if not caller.is_founding_admin:
        raise HTTPException(403, detail={"error": "forbidden", "message": "Founding admin only."})
    try:
        result = action()
        event = audit_event(result) if audit_event else None
        if event:
            audit_log_service.record(
                db, university_id=caller.university_id, actor_id=caller.id,
                election_id=election_id, action=event[0], detail=event[1])
        db.commit()
        return result
    except election_service.ElectionError as exc:
        db.rollback()
        raise _http_from_election_error(exc)


@router.put("/{election_id}/key")
def upload_key_route(election_id: uuid.UUID, body: KeyUploadRequest,
                     caller: CurrentMember = Depends(require_admin),
                     db: Session = Depends(get_db)):
    return _key_action(db, caller, lambda: election_key_service.upload_key(
        db, election_id=election_id, university_id=caller.university_id,
        public_key=body.public_key, ceremony=body.ceremony,
        trustee_signing_keys=body.trustee_signing_keys),
        election_id=election_id,
        audit_event=lambda r: ("key.uploaded", {
            "fingerprint": r["fingerprint"],
            "trustee_keys": r["trustee_signing_keys_on_file"]}))


@router.post("/{election_id}/key/challenge")
def key_challenge_route(election_id: uuid.UUID,
                        caller: CurrentMember = Depends(require_admin),
                        db: Session = Depends(get_db)):
    return _key_action(db, caller, lambda: election_key_service.new_challenge(
        db, election_id=election_id, university_id=caller.university_id))


@router.post("/{election_id}/key/verify")
def key_verify_route(election_id: uuid.UUID, body: KeyVerifyRequest,
                     caller: CurrentMember = Depends(require_admin),
                     db: Session = Depends(get_db)):
    return _key_action(db, caller, lambda: election_key_service.verify_challenge(
        db, election_id=election_id, university_id=caller.university_id,
        answer=body.answer),
        election_id=election_id,
        audit_event=lambda r: ("key.tested", {"fingerprint": r["fingerprint"]})
        if r.get("tested") else None)
