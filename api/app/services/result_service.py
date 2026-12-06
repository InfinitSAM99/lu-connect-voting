"""
Submitting a tally result. NEEDS INDEPENDENT SECURITY REVIEW.

The server cannot count (it has no key). It checks that a submitted result is
CONSISTENT with what it knows: same election, same observer fingerprint, same
ballot count, the real positions and approved candidates, and totals that add
up. Whether the numbers are right is what the trustees' signatures say.
"""
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core import tally
from app.models.election import Candidate, ElectionPosition
from app.models.voting import ElectionResult
from app.services import ballot_audit_service as audit
from app.services import election_service as es

MAX_RESULTS_PER_ELECTION = 20
_TOP = {"election_id", "ballots", "valid", "spoiled", "positions",
        "observer_fingerprint"}


class ResultRejected(es.ElectionError):
    """The result does not fit this election."""


def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def check_result(session, election_id, result, report) -> None:
    if not isinstance(result, dict) or set(result) != _TOP:
        raise ResultRejected("Result has missing or unexpected fields.")
    if result["election_id"] != str(election_id):
        raise ResultRejected("Result is for a different election.")
    if result["observer_fingerprint"] != report["fingerprint"]:
        raise ResultRejected("Result was counted from a different set of ballots.")
    ballots, valid, spoiled = result["ballots"], result["valid"], result["spoiled"]
    if not (_int(ballots) and _int(valid) and _int(spoiled)):
        raise ResultRejected("Counts must be whole numbers.")
    if ballots != report["ballot_count"]:
        raise ResultRejected("Ballot count does not match the ballots on record.")
    if valid + spoiled != ballots:
        raise ResultRejected("Valid plus spoiled must equal the ballots.")

    positions = session.execute(
        select(ElectionPosition).where(ElectionPosition.election_id == election_id)
    ).scalars().all()
    approved: dict = {p.id: set() for p in positions}
    for cid, pid in session.execute(
        select(Candidate.id, Candidate.position_id).where(
            Candidate.position_id.in_(list(approved) or [None]),
            Candidate.status == "approved")
    ):
        approved[pid].add(str(cid))
    got = result["positions"]
    if not isinstance(got, dict) or set(got) != {str(p.id) for p in positions}:
        raise ResultRejected("Result does not list exactly the election's positions.")
    for p in positions:
        info = got[str(p.id)]
        if not isinstance(info, dict) or set(info) != {"candidates", "skipped"}:
            raise ResultRejected("A position in the result is malformed.")
        cands, skipped = info["candidates"], info["skipped"]
        if (not isinstance(cands, dict) or set(cands) != approved[p.id]
                or not _int(skipped) or not all(_int(v) for v in cands.values())):
            raise ResultRejected("A position's candidates do not match the election.")
        if sum(cands.values()) + skipped != valid:
            raise ResultRejected("A position's totals do not add up to the valid ballots.")
        if p.is_required and skipped:
            raise ResultRejected("A required position cannot have skipped ballots.")


def submit_result(session, *, election_id, university_id, result) -> dict:
    election = es._load_election(
        session, election_id=election_id, university_id=university_id)
    if election.status != "closed":
        raise es.ElectionLocked("Results are accepted only while the election is closed.")
    report = audit.observer_report(session, election_id=election_id)
    check_result(session, election_id, result, report)
    digest = tally.result_digest(result)
    n = session.execute(
        select(func.count()).select_from(ElectionResult)
        .where(ElectionResult.election_id == election_id)
    ).scalar_one()
    if n >= MAX_RESULTS_PER_ELECTION:
        raise ResultRejected("Too many results have been submitted for this election.")
    inserted = session.execute(
        pg_insert(ElectionResult.__table__)
        .values(election_id=election_id, digest=digest, result=result)
        .on_conflict_do_nothing()
        .returning(ElectionResult.__table__.c.digest)
    ).first()
    return {"digest": digest, "recorded": inserted is not None}
