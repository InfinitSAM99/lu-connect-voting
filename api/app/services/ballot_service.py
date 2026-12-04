"""Cast one encrypted ballot. Ballot rows carry no voter and no timestamp."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import secrets
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core import ballot_crypto
from app.models.election import Candidate, Election, ElectionPosition
from app.models.voting import Ballot, ElectionKey, VoterParticipation


class VoteError(Exception):
    status_code = 400
    code = "vote_error"


class ElectionNotFound(VoteError):
    status_code, code = 404, "election_not_found"


class VotingNotOpen(VoteError):
    status_code, code = 409, "voting_not_open"


class VotingNotReady(VoteError):
    status_code, code = 409, "voting_not_ready"


class InvalidBallot(VoteError):
    status_code, code = 422, "invalid_ballot"


class AlreadyVoted(VoteError):
    status_code, code = 409, "already_voted"


def _pad(payload: bytes, n_positions: int) -> bytes:
    """Same plaintext size for every voter in an election."""
    target = 1024 * math.ceil((4 + 64 + 90 * n_positions) / 1024)
    return len(payload).to_bytes(4, "big") + payload + b"\0" * (
        target - 4 - len(payload)
    )


def cast_vote(
    session: Session,
    *,
    election_id: UUID,
    university_id: UUID,
    member_id: UUID,
    choices: dict[UUID, UUID],
) -> str:
    """Returns the receipt code. Caller commits."""
    # FOR SHARE: a status change by an admin waits for this vote.
    row = session.execute(
        select(Election, func.now().label("db_now"))
        .where(
            Election.id == election_id,
            Election.university_id == university_id,
        )
        .with_for_update(read=True, of=Election)
    ).first()
    if row is None:
        raise ElectionNotFound("Election not found.")
    election, db_now = row

    # Status AND database time, never the app clock.
    if (
        election.status != "voting"
        or election.starts_at is None
        or election.ends_at is None
        or not (election.starts_at <= db_now < election.ends_at)
    ):
        raise VotingNotOpen("Voting is not open for this election.")

    key = session.get(ElectionKey, election_id)
    if key is None or key.tested_at is None:
        raise VotingNotReady("This election has no tested key.")

    positions = session.execute(
        select(ElectionPosition)
        .where(ElectionPosition.election_id == election_id)
        .order_by(ElectionPosition.id)
    ).scalars().all()
    pos_ids = {p.id for p in positions}

    unknown = set(choices) - pos_ids
    if unknown:
        raise InvalidBallot("Ballot names a position not in this election.")

    approved: dict[UUID, set[UUID]] = {p.id: set() for p in positions}
    for cid, pid in session.execute(
        select(Candidate.id, Candidate.position_id).where(
            Candidate.position_id.in_(pos_ids),
            Candidate.status == "approved",
        )
    ):
        approved[pid].add(cid)

    ballot: dict[str, str | None] = {}
    for p in positions:
        pick = choices.get(p.id)
        if pick is None:
            if p.is_required:
                raise InvalidBallot(f"Position '{p.title}' is required.")
            ballot[str(p.id)] = None
        elif pick not in approved[p.id]:
            raise InvalidBallot(
                f"Not an approved candidate for '{p.title}'."
            )
        else:
            ballot[str(p.id)] = str(pick)

    # Double-vote guard. A concurrent duplicate waits on the first
    # insert, then does nothing.
    inserted = session.execute(
        pg_insert(VoterParticipation.__table__)
        .values(election_id=election_id, member_id=member_id)
        .on_conflict_do_nothing()
        .returning(VoterParticipation.__table__.c.member_id)
    ).first()
    if inserted is None:
        raise AlreadyVoted("You have already voted in this election.")

    plaintext = _pad(
        json.dumps(ballot, sort_keys=True, separators=(",", ":")).encode(),
        len(positions),
    )
    receipt = "LU-" + secrets.token_urlsafe(16)
    session.add(
        Ballot(
            election_id=election_id,
            ciphertext=ballot_crypto.seal(
                base64.b64decode(key.public_key), plaintext,
                ballot_crypto.context("ballot", election_id),
            ),
            receipt_hash=hashlib.sha256(receipt.encode()).hexdigest(),
        )
    )
    session.flush()
    return receipt
