"""Receipt check and observer fingerprint. Reveals no choices and no voters."""
from __future__ import annotations

import hashlib
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.election import Election
from app.models.voting import Ballot, ElectionKey, VoterParticipation
from app.services.ballot_service import ElectionNotFound, VoteError

ALGORITHM = (
    "lu-observer-v1: leaf = sha256(ciphertext) hex; sort leaves ascending; "
    "fingerprint = sha256('lu-observer-v1\\n' + election_id + '\\n' + count "
    "+ '\\n' + '\\n'.join(leaves)) hex"
)


class ResultsNotAvailable(VoteError):
    status_code, code = 409, "observer_data_not_available"


def compute_fingerprint(election_id: UUID, leaves: list[str]) -> str:
    leaves = sorted(leaves)
    data = "lu-observer-v1\n{}\n{}\n{}".format(
        election_id, len(leaves), "\n".join(leaves)
    )
    return hashlib.sha256(data.encode()).hexdigest()


def _election(session: Session, election_id: UUID):
    row = session.execute(
        select(Election, func.now()).where(Election.id == election_id)
    ).first()
    if row is None:
        raise ElectionNotFound("Election not found.")
    return row


def check_receipt(session: Session, *, election_id: UUID, receipt: str) -> bool:
    _election(session, election_id)
    h = hashlib.sha256(receipt.strip().encode()).hexdigest()
    return session.execute(
        select(Ballot.id).where(
            Ballot.election_id == election_id, Ballot.receipt_hash == h
        )
    ).first() is not None


def observer_report(session: Session, *, election_id: UUID) -> dict:
    election, db_now = _election(session, election_id)
    ok = election.status in ("closed", "certified") or (
        election.status == "archived"
        and election.ends_at is not None
        and db_now >= election.ends_at
    )
    if not ok:
        raise ResultsNotAvailable(
            "Observer data is available only after voting has closed."
        )
    blobs = session.execute(
        select(Ballot.ciphertext).where(Ballot.election_id == election_id)
    ).scalars().all()
    leaves = sorted(hashlib.sha256(bytes(b)).hexdigest() for b in blobs)
    participation = session.execute(
        select(func.count()).select_from(VoterParticipation)
        .where(VoterParticipation.election_id == election_id)
    ).scalar_one()
    key = session.get(ElectionKey, election_id)
    return {
        "election_id": str(election_id),
        "status": election.status,
        "ballot_count": len(leaves),
        "participation_count": participation,
        "counts_match": participation == len(leaves),
        "key_fingerprint": key.fingerprint if key else None,
        "fingerprint": compute_fingerprint(election_id, leaves),
        "algorithm": ALGORITHM,
        "ballot_hashes": leaves,
    }
