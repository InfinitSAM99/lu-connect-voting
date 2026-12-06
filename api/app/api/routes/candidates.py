"""
Candidate management endpoints (admin-only).

All routes require an authenticated admin and are scoped to the
caller's university. Candidate mutations are only permitted while
the parent election is in a mutable state (draft/nominations) —
enforced by the service layer via `_assert_not_locked`.

Routes are nested under the existing election/position path shape
to keep the URL space consistent with `elections.py`.
"""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.schemas.candidate import (
    CandidateCreateRequest,
    CandidatePublic,
    CandidateStatusUpdateRequest,
)
from app.services import audit_log_service
from app.services import candidate_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/candidates", tags=["candidates"])


def _http_from_candidate_error(exc: candidate_service.CandidateError) -> HTTPException:
    if isinstance(exc, candidate_service.CandidateNotFound):
        return HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": str(exc)},
        )
    if isinstance(exc, candidate_service.InvalidCandidateStatusTransition):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "invalid_transition", "message": str(exc)},
        )
    if isinstance(exc, candidate_service.ElectionCandidatesLocked):
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error": "candidates_locked", "message": str(exc)},
        )
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"error": "candidate_error", "message": str(exc)},
    )


# ----------------------------------------------------------------------
# Add candidate
# ----------------------------------------------------------------------

@router.post(
    "/elections/{election_id}/positions/{position_id}",
    response_model=CandidatePublic,
    status_code=status.HTTP_201_CREATED,
    summary="Add a candidate to a position",
)
def add_candidate_route(
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    body: CandidateCreateRequest,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CandidatePublic:
    try:
        candidate = candidate_service.add_candidate(
            db,
            university_id=caller.university_id,
            election_id=election_id,
            position_id=position_id,
            data=body,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            election_id=election_id, action="candidate.added",
            detail={"candidate_id": str(candidate.id), "position_id": str(position_id)})
        db.commit()
    except candidate_service.CandidateError as exc:
        db.rollback()
        raise _http_from_candidate_error(exc)
    except Exception:
        db.rollback()
        logger.exception("add_candidate failed")
        raise HTTPException(
            500, detail={"error": "internal_error", "message": "Unexpected error."}
        )

    return CandidatePublic.model_validate(candidate)


# ----------------------------------------------------------------------
# List candidates for a position
# ----------------------------------------------------------------------

@router.get(
    "/elections/{election_id}/positions/{position_id}",
    response_model=list[CandidatePublic],
    summary="List candidates for a position",
)
def list_candidates_route(
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[CandidatePublic]:
    try:
        candidates = candidate_service.list_candidates(
            db,
            university_id=caller.university_id,
            election_id=election_id,
            position_id=position_id,
        )
    except candidate_service.CandidateError as exc:
        raise _http_from_candidate_error(exc)

    return [CandidatePublic.model_validate(c) for c in candidates]


# ----------------------------------------------------------------------
# Update candidate status
# ----------------------------------------------------------------------

@router.patch(
    "/elections/{election_id}/positions/{position_id}/{candidate_id}/status",
    response_model=CandidatePublic,
    summary="Transition a candidate to a new status",
)
def update_candidate_status_route(
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    candidate_id: uuid.UUID,
    body: CandidateStatusUpdateRequest,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CandidatePublic:
    try:
        candidate = candidate_service.update_candidate_status(
            db,
            university_id=caller.university_id,
            election_id=election_id,
            position_id=position_id,
            candidate_id=candidate_id,
            new_status=body.status,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            election_id=election_id, action="candidate.status_changed",
            detail={"candidate_id": str(candidate_id), "to": body.status})
        db.commit()
    except candidate_service.CandidateError as exc:
        db.rollback()
        raise _http_from_candidate_error(exc)
    except Exception:
        db.rollback()
        logger.exception("update_candidate_status failed")
        raise HTTPException(
            500, detail={"error": "internal_error", "message": "Unexpected error."}
        )

    return CandidatePublic.model_validate(candidate)


# ----------------------------------------------------------------------
# Delete candidate
# ----------------------------------------------------------------------

@router.delete(
    "/elections/{election_id}/positions/{position_id}/{candidate_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a pending or rejected candidate",
)
def delete_candidate_route(
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    candidate_id: uuid.UUID,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    try:
        candidate_service.delete_candidate(
            db,
            university_id=caller.university_id,
            election_id=election_id,
            position_id=position_id,
            candidate_id=candidate_id,
        )
        audit_log_service.record(
            db, university_id=caller.university_id, actor_id=caller.id,
            election_id=election_id, action="candidate.deleted",
            detail={"candidate_id": str(candidate_id)})
        db.commit()
    except candidate_service.CandidateError as exc:
        db.rollback()
        raise _http_from_candidate_error(exc)
    except Exception:
        db.rollback()
        logger.exception("delete_candidate failed")
        raise HTTPException(
            500, detail={"error": "internal_error", "message": "Unexpected error."}
        )

    return Response(status_code=status.HTTP_204_NO_CONTENT)
