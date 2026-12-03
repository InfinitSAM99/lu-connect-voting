"""
Candidate management logic.

Rules:
- Candidates belong to a specific election position.
- Elections can only accept candidate changes while in 'draft' or
  'nominations' status. Once 'voting' begins, candidates are frozen.
- Candidate numbers must be unique within a position (DB constraint + check).
- Status transitions: pending -> approved | rejected; approved -> withdrawn.
"""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.election import Election, ElectionPosition, Candidate
from app.schemas.candidate import CandidateCreateRequest

logger = logging.getLogger(__name__)


class CandidateError(Exception):
    """Base class for candidate errors."""


class CandidateNotFound(CandidateError):
    """Candidate not found or does not belong to this university."""


class InvalidCandidateStatusTransition(CandidateError):
    """The requested status change is not allowed."""


class ElectionCandidatesLocked(CandidateError):
    """The election is not in a state that allows candidate changes."""


# A candidate can only be modified while the election is in these states.
MUTABLE_ELECTION_STATES = {"draft", "nominations"}

# Status state machine
VALID_CANDIDATE_TRANSITIONS = {
    "pending": {"approved", "rejected"},
    "approved": {"withdrawn"},
    "rejected": set(),
    "withdrawn": set(),
}


def _load_position(
    session: Session,
    *,
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    university_id: uuid.UUID,
) -> tuple[Election, ElectionPosition]:
    """
    Load election and position, verifying they belong to the caller's
    university and that the position belongs to the given election.
    """
    election = session.execute(
        select(Election).where(
            Election.id == election_id,
            Election.university_id == university_id,
        )
    ).scalar_one_or_none()
    if election is None:
        raise CandidateError("Election not found in your university.")

    position = session.execute(
        select(ElectionPosition).where(
            ElectionPosition.id == position_id,
            ElectionPosition.election_id == election_id,
        )
    ).scalar_one_or_none()
    if position is None:
        raise CandidateError("Position not found in this election.")

    return election, position


def _assert_not_locked(election: Election) -> None:
    if election.status not in MUTABLE_ELECTION_STATES:
        raise ElectionCandidatesLocked(
            f"Candidates cannot be modified once election is '{election.status}'."
        )


def _load_candidate(
    session: Session,
    *,
    candidate_id: uuid.UUID,
    position_id: uuid.UUID,
) -> Candidate:
    candidate = session.execute(
        select(Candidate).where(
            Candidate.id == candidate_id,
            Candidate.position_id == position_id,
        )
    ).scalar_one_or_none()
    if candidate is None:
        raise CandidateNotFound("Candidate not found.")
    return candidate


def add_candidate(
    session: Session,
    *,
    university_id: uuid.UUID,
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    data: CandidateCreateRequest,
) -> Candidate:
    election, _position = _load_position(
        session,
        election_id=election_id,
        position_id=position_id,
        university_id=university_id,
    )
    _assert_not_locked(election)

    candidate = Candidate(
        id=uuid.uuid4(),
        position_id=position_id,
        candidate_number=data.candidate_number,
        full_name=data.full_name,
        manifesto=data.manifesto,
        photo_url=data.photo_url,
        status="pending",
    )
    session.add(candidate)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise CandidateError(
            f"Candidate number {data.candidate_number} already exists for this position."
        ) from exc

    logger.info(
        "Added candidate %s (#%s) to position %s",
        candidate.id, data.candidate_number, position_id,
    )
    return candidate


def list_candidates(
    session: Session,
    *,
    university_id: uuid.UUID,
    election_id: uuid.UUID,
    position_id: uuid.UUID,
) -> list[Candidate]:
    _load_position(
        session,
        election_id=election_id,
        position_id=position_id,
        university_id=university_id,
    )
    return list(
        session.execute(
            select(Candidate)
            .where(Candidate.position_id == position_id)
            .order_by(Candidate.candidate_number)
        ).scalars().all()
    )


def update_candidate_status(
    session: Session,
    *,
    university_id: uuid.UUID,
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    candidate_id: uuid.UUID,
    new_status: str,
) -> Candidate:
    election, _position = _load_position(
        session,
        election_id=election_id,
        position_id=position_id,
        university_id=university_id,
    )
    _assert_not_locked(election)

    candidate = _load_candidate(
        session, candidate_id=candidate_id, position_id=position_id
    )

    if new_status == candidate.status:
        return candidate  # idempotent

    allowed = VALID_CANDIDATE_TRANSITIONS.get(candidate.status, set())
    if new_status not in allowed:
        raise InvalidCandidateStatusTransition(
            f"Cannot transition candidate from '{candidate.status}' to '{new_status}'. "
            f"Allowed: {sorted(allowed)}"
        )

    candidate.status = new_status
    session.flush()
    logger.info(
        "Candidate %s transitioned %s -> %s",
        candidate.id, candidate.status, new_status,
    )
    return candidate


def delete_candidate(
    session: Session,
    *,
    university_id: uuid.UUID,
    election_id: uuid.UUID,
    position_id: uuid.UUID,
    candidate_id: uuid.UUID,
) -> None:
    election, _position = _load_position(
        session,
        election_id=election_id,
        position_id=position_id,
        university_id=university_id,
    )
    _assert_not_locked(election)

    candidate = _load_candidate(
        session, candidate_id=candidate_id, position_id=position_id
    )

    if candidate.status not in {"pending", "rejected"}:
        raise CandidateError(
            f"Cannot delete a '{candidate.status}' candidate. "
            "Withdraw approved candidates instead to preserve history."
        )

    session.delete(candidate)
    session.flush()
    logger.info("Deleted candidate %s from position %s", candidate_id, position_id)
