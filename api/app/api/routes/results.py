"""Tally results: the founding admin submits, trustees sign, the public reads."""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.api.routes.observer import _tenant_from_election
from app.models.election import Candidate, Election, ElectionPosition
from app.models.voting import ElectionKey, ElectionResult, TrusteeSignature
from app.services import audit_log_service
from app.services import ballot_audit_service as audit
from app.services import election_service as es
from app.services import result_query
from app.services import result_service as svc
from app.services.rate_limit_service import rate_limit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/elections", tags=["results"])

_PUBLISHED_STATES = ("certified", "archived")


class ResultSubmit(BaseModel):
    result: dict


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, es.ElectionNotFound):
        code, err = 404, "not_found"
    elif isinstance(exc, svc.ResultRejected):
        code, err = 422, "result_rejected"
    elif isinstance(exc, es.ElectionLocked):
        code, err = 409, "election_locked"
    elif isinstance(exc, audit.VoteError):
        code, err = exc.status_code, exc.code
    else:
        code, err = 400, "election_error"
    return HTTPException(code, detail={"error": err, "message": str(exc)})


@router.post("/{election_id}/results",
             summary="Founding admin: submit the tally result (totals only)")
def submit_result_route(
    election_id: UUID,
    body: ResultSubmit,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not caller.is_founding_admin:
        raise HTTPException(403, detail={
            "error": "forbidden", "message": "Founding admin only."})
    try:
        out = svc.submit_result(
            db, election_id=election_id, university_id=caller.university_id,
            result=body.result)
        if out["recorded"]:
            audit_log_service.record(
                db, university_id=caller.university_id, actor_id=caller.id,
                election_id=election_id, action="result.submitted",
                detail={"digest": out["digest"]})
        db.commit()
        return out
    except (es.ElectionError, audit.VoteError) as exc:
        db.rollback()
        raise _http(exc)
    except Exception:
        db.rollback()
        logger.exception("submit_result failed unexpectedly")
        raise HTTPException(500, detail={
            "error": "internal_error", "message": "Unexpected error."})


@router.get(
    "/{election_id}/results",
    dependencies=[Depends(rate_limit("results", 30, 60)),
                  Depends(_tenant_from_election)],
    summary="Public: the certified result with its trustee signatures",
)
def get_results_route(election_id: UUID, db: Session = Depends(get_db)) -> dict:
    election = db.execute(
        select(Election).where(Election.id == election_id)).scalar_one_or_none()
    digest = result_query.signed_digest(db, election_id) if election else None
    if election is None or election.status not in _PUBLISHED_STATES or digest is None:
        raise HTTPException(404, detail={
            "error": "not_found", "message": "No published result for this election."})
    row = db.get(ElectionResult, (election_id, digest))
    sigs = db.execute(
        select(TrusteeSignature).where(
            TrusteeSignature.election_id == election_id,
            TrusteeSignature.kind == "result",
            TrusteeSignature.subject == digest,
        ).order_by(TrusteeSignature.trustee)
    ).scalars().all()
    key = db.get(ElectionKey, election_id)
    positions = db.execute(
        select(ElectionPosition).where(ElectionPosition.election_id == election_id)
        .order_by(ElectionPosition.display_order)
    ).scalars().all()
    names: dict = {p.id: [] for p in positions}
    for c in db.execute(
        select(Candidate).where(
            Candidate.position_id.in_([p.id for p in positions] or [None]),
            Candidate.status == "approved",
        ).order_by(Candidate.candidate_number)
    ).scalars():
        names[c.position_id].append({
            "id": str(c.id), "candidate_number": c.candidate_number,
            "full_name": c.full_name})
    return {
        "election_id": str(election_id),
        "name": election.name,
        "digest": digest,
        "result": row.result,
        "positions": [
            {"id": str(p.id), "title": p.title, "candidates": names[p.id]}
            for p in positions],
        "signatures": [{"trustee": r.trustee, "signature": r.signature} for r in sigs],
        "ceremony": key.ceremony if key else None,
        "trustee_signing_keys": key.trustee_signing_keys if key else None,
    }
