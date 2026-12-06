"""
Election management logic.

Enforces:
- Tenant isolation (every query scoped by university_id).
- Status transitions via an explicit state machine.
- Date consistency (ends_at > starts_at).
- Locking: positions cannot be modified once voting opens.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.election import Candidate, Election, ElectionPosition
from app.models.voting import ElectionKey, TrusteeSignature
from app.services import audit_log_service, result_query
from app.schemas.election import ElectionCreateRequest, PositionCreateRequest

logger = logging.getLogger(__name__)


class ElectionError(Exception):
    """Base class for election errors."""


class ElectionNotFound(ElectionError):
    """The election does not exist or does not belong to this university."""


class InvalidStatusTransition(ElectionError):
    """The requested status change is not allowed by the state machine."""


class ElectionLocked(ElectionError):
    """The election is no longer in draft; cannot modify structure."""


class InvalidElectionDates(ElectionError):
    """The provided dates are invalid."""


class ElectionNotReady(ElectionError):
    """Voting cannot open yet."""


# The state machine
VALID_TRANSITIONS = {
    "draft": {"nominations", "archived"},
    "nominations": {"scheduled", "draft", "archived"},
    "scheduled": {"voting", "nominations", "archived"},
    "voting": {"closed", "archived"},
    "closed": {"certified", "archived"},
    "certified": {"archived"},
    "archived": set(),  # terminal
}


def _load_election(
    session: Session, *, election_id: uuid.UUID, university_id: uuid.UUID
) -> Election:
    election = session.execute(
        select(Election).where(
            Election.id == election_id,
            Election.university_id == university_id,
        )
    ).scalar_one_or_none()
    if election is None:
        raise ElectionNotFound("Election not found in your university.")
    return election


def create_election(
    session: Session,
    *,
    university_id: uuid.UUID,
    data: ElectionCreateRequest,
) -> Election:
    now = datetime.now(timezone.utc)
    if data.starts_at and data.starts_at < now:
        raise InvalidElectionDates("starts_at must be in the future.")
    if data.ends_at and data.ends_at < now:
        raise InvalidElectionDates("ends_at must be in the future.")

    election = Election(
        id=uuid.uuid4(),
        university_id=university_id,
        name=data.name,
        description=data.description,
        status="draft",
        starts_at=data.starts_at,
        ends_at=data.ends_at,
    )
    session.add(election)
    session.flush()
    logger.info("Created election %s for university %s", election.id, university_id)
    return election


def _require_ready_for_voting(session: Session, election: Election) -> None:
    now = session.execute(select(func.now())).scalar_one()
    if election.ends_at <= now:
        raise ElectionNotReady("ends_at has already passed.")
    key = session.get(ElectionKey, election.id)
    if key is None or key.tested_at is None:
        raise ElectionNotReady("A tested election key is required.")
    positions = session.execute(
        select(ElectionPosition).where(ElectionPosition.election_id == election.id)
    ).scalars().all()
    if not positions:
        raise ElectionNotReady("The election has no positions.")
    covered = set(session.execute(
        select(Candidate.position_id)
        .join(ElectionPosition, Candidate.position_id == ElectionPosition.id)
        .where(ElectionPosition.election_id == election.id, Candidate.status == "approved")
    ).scalars())
    missing = [p.title for p in positions if p.id not in covered]
    if missing:
        raise ElectionNotReady(f"No approved candidate for: {', '.join(missing)}")
    # The key is only as trustworthy as the people who confirmed it: two
    # different trustees must have signed THIS key's fingerprint.
    attested = session.execute(
        select(func.count(func.distinct(TrusteeSignature.trustee))).where(
            TrusteeSignature.election_id == election.id,
            TrusteeSignature.kind == "key",
            TrusteeSignature.subject == key.fingerprint,
        )
    ).scalar_one()
    if attested < 2:
        raise ElectionNotReady(
            "Two trustees must sign the election key fingerprint.")


def update_election_status(
    session: Session,
    *,
    election_id: uuid.UUID,
    university_id: uuid.UUID,
    new_status: str,
    actor_id: uuid.UUID | None = None,
) -> Election:
    election = _load_election(
        session, election_id=election_id, university_id=university_id
    )

    if new_status == election.status:
        return election  # Idempotent

    allowed = VALID_TRANSITIONS.get(election.status, set())
    if new_status not in allowed:
        raise InvalidStatusTransition(
            f"Cannot transition from '{election.status}' to '{new_status}'. "
            f"Allowed: {sorted(allowed)}"
        )

    if election.status == "voting":
        now = session.execute(select(func.now())).scalar_one()
        if election.ends_at is None or now < election.ends_at:
            raise InvalidStatusTransition("Voting cannot stop before ends_at.")

    # Additional guardrails
    if new_status in ("scheduled", "voting") and not (election.starts_at and election.ends_at):
        raise InvalidElectionDates(
            "Cannot schedule or open voting without starts_at and ends_at."
        )

    if new_status == "voting":
        _require_ready_for_voting(session, election)

    if new_status == "certified" and result_query.signed_digest(
            session, election.id) is None:
        raise ElectionNotReady(
            "Submit the result and have two trustees sign its digest first.")

    old_status = election.status
    election.status = new_status
    session.flush()
    if new_status == "voting":
        snapshot = candidate_snapshot(session, election.id)
        audit_log_service.record(
            session, university_id=university_id, actor_id=actor_id,
            election_id=election.id, action="election.voting_opened",
            detail=snapshot)
    audit_log_service.record(
        session, university_id=university_id, actor_id=actor_id,
        election_id=election.id, action="election.status_changed",
        detail={"from": old_status, "to": new_status})
    logger.info("Election %s transitioned %s -> %s", election.id, old_status, new_status)
    return election


def add_position(
    session: Session,
    *,
    election_id: uuid.UUID,
    university_id: uuid.UUID,
    data: PositionCreateRequest,
) -> ElectionPosition:
    election = _load_election(
        session, election_id=election_id, university_id=university_id
    )

    if election.status != "draft":
        raise ElectionLocked(
            f"Cannot add positions once election is '{election.status}'."
        )

    # Check for duplicate title within the election
    existing = session.execute(
        select(ElectionPosition).where(
            ElectionPosition.election_id == election_id,
            ElectionPosition.title == data.title,
        )
    ).scalar_one_or_none()
    if existing:
        raise ElectionError(f"Position '{data.title}' already exists in this election.")

    position = ElectionPosition(
        id=uuid.uuid4(),
        election_id=election_id,
        title=data.title,
        description=data.description,
        display_order=data.display_order,
        candidate_slots=data.candidate_slots,
        is_required=data.is_required,
    )
    session.add(position)
    session.flush()
    logger.info("Added position %s to election %s", position.id, election_id)
    return position


def candidate_snapshot(session: Session, election_id: uuid.UUID) -> dict:
    """The ballot as it stands when voting opens: every position with its
    APPROVED candidates (ids, numbers, names), plus a sha256 digest of the
    canonical JSON. Written to the append-only audit log, so the candidate
    list that voters saw can be shown later even if rows change in the
    database. Contains no student data."""
    positions = session.execute(
        select(ElectionPosition).where(ElectionPosition.election_id == election_id)
        .order_by(ElectionPosition.display_order, ElectionPosition.id)
    ).scalars().all()
    out = []
    for p in positions:
        cands = session.execute(
            select(Candidate).where(Candidate.position_id == p.id,
                                    Candidate.status == "approved")
            .order_by(Candidate.candidate_number)
        ).scalars().all()
        out.append({
            "position_id": str(p.id), "title": p.title,
            "is_required": bool(p.is_required),
            "candidates": [{"id": str(c.id), "number": c.candidate_number,
                            "full_name": c.full_name} for c in cands],
        })
    digest = hashlib.sha256(json.dumps(
        out, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"positions": out, "digest": digest}

