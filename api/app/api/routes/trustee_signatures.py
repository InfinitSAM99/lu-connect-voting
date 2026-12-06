"""Trustee signatures (founding admin submits) and the public key page."""
from __future__ import annotations

import logging
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.api.routes.observer import _tenant_from_election
from app.models.election import Election
from app.models.voting import ElectionKey, TrusteeSignature
from app.services import ballot_audit_service as audit
from app.services import election_service as es
from app.services import audit_log_service
from app.services import trustee_signature_service as svc
from app.services.rate_limit_service import rate_limit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/elections", tags=["trustee-signatures"])

# Same visibility as the student ballot view, plus archived.
_PUBLIC_STATES = ("scheduled", "voting", "closed", "certified", "archived")


class SignatureSubmit(BaseModel):
    kind: Literal["key", "close", "result"]
    signature: str = Field(min_length=10, max_length=400)
    # Only for kind "result": the digest of the submitted result being signed.
    subject: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, es.ElectionNotFound):
        code, err = 404, "not_found"
    elif isinstance(exc, svc.SignatureRejected):
        code, err = 422, "signature_rejected"
    elif isinstance(exc, es.ElectionLocked):
        code, err = 409, "election_locked"
    elif isinstance(exc, audit.VoteError):
        code, err = exc.status_code, exc.code
    else:
        code, err = 400, "election_error"
    return HTTPException(code, detail={"error": err, "message": str(exc)})


@router.post(
    "/{election_id}/signatures",
    summary="Founding admin: record a trustee's signature",
)
def submit_signature_route(
    election_id: UUID,
    body: SignatureSubmit,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if not caller.is_founding_admin:
        raise HTTPException(403, detail={
            "error": "forbidden", "message": "Founding admin only."})
    try:
        result = svc.submit(
            db, election_id=election_id, university_id=caller.university_id,
            kind=body.kind, line=body.signature, subject=body.subject)
        if result["recorded"]:
            audit_log_service.record(
                db, university_id=caller.university_id, actor_id=caller.id,
                election_id=election_id, action="signature.recorded",
                detail={"kind": result["kind"], "trustee": result["trustee"]})
        db.commit()
        return result
    except (es.ElectionError, audit.VoteError) as exc:
        db.rollback()
        raise _http(exc)
    except Exception:
        db.rollback()
        logger.exception("submit_signature failed unexpectedly")
        raise HTTPException(500, detail={
            "error": "internal_error", "message": "Unexpected error."})


@router.get(
    "/{election_id}/key",
    dependencies=[Depends(rate_limit("key_info", 30, 60)),
                  Depends(_tenant_from_election)],
    summary="Public: election key fingerprint, trustee keys and signatures",
)
def key_info_route(election_id: UUID, db: Session = Depends(get_db)) -> dict:
    election = db.execute(
        select(Election).where(Election.id == election_id)).scalar_one_or_none()
    key = db.get(ElectionKey, election_id) if election else None
    if election is None or key is None or election.status not in _PUBLIC_STATES:
        raise HTTPException(404, detail={
            "error": "not_found", "message": "No published key for this election."})
    rows = db.execute(
        select(TrusteeSignature).where(
            TrusteeSignature.election_id == election_id,
            TrusteeSignature.kind == "key",
            TrusteeSignature.subject == key.fingerprint,
        ).order_by(TrusteeSignature.trustee)
    ).scalars().all()
    return {
        "election_id": str(election_id),
        "public_key": key.public_key,
        "fingerprint": key.fingerprint,
        "tested": key.tested_at is not None,
        "ceremony": key.ceremony,
        "trustee_signing_keys": key.trustee_signing_keys,
        "key_attestations": [
            {"trustee": r.trustee, "signature": r.signature} for r in rows],
    }
