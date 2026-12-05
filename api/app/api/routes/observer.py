"""Public, rate-limited: receipt check and observer report."""
from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.database import get_db
from sqlalchemy import text
from app.core.database import set_tenant
from app.services import ballot_audit_service as svc
from app.services.rate_limit_service import rate_limit

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/elections", tags=["observer"])


class ReceiptCheckRequest(BaseModel):
    receipt: str = Field(min_length=8, max_length=100)


def _tenant_from_election(
    election_id: UUID, db: Session = Depends(get_db)
) -> None:
    """RLS: resolve the tenant from the election id before any query.
    Unknown election -> no tenant -> RLS hides everything."""
    uid = db.execute(
        text("SELECT tenant_for_election(:i)"), {"i": election_id}
    ).scalar()
    if uid is not None:
        set_tenant(db, uid)


def _fail(exc: svc.VoteError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"error": exc.code, "message": str(exc)},
    )


@router.post(
    "/{election_id}/receipts/check",
    dependencies=[Depends(rate_limit("receipt_check", 10, 60)), Depends(_tenant_from_election)],
    summary="Check that a receipt matches a recorded ballot",
)
def check_receipt_route(
    election_id: UUID, body: ReceiptCheckRequest, db: Session = Depends(get_db)
) -> dict:
    try:
        found = svc.check_receipt(db, election_id=election_id, receipt=body.receipt)
    except svc.VoteError as exc:
        raise _fail(exc)
    return {"found": found}


@router.get(
    "/{election_id}/observer",
    dependencies=[Depends(rate_limit("observer", 30, 60)), Depends(_tenant_from_election)],
    summary="Public ballot fingerprint, available after voting closes",
)
def observer_route(election_id: UUID, db: Session = Depends(get_db)) -> dict:
    try:
        return svc.observer_report(db, election_id=election_id)
    except svc.VoteError as exc:
        raise _fail(exc)
