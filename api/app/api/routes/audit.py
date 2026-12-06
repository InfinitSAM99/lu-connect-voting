"""GET /audit: what the admins of this university did, newest first."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.services import audit_log_service

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("", summary="Admin: audit log of this university, newest first")
def list_audit_route(
    election_id: UUID | None = None,
    before_id: int | None = Query(None, ge=1),
    limit: int = Query(50, ge=1, le=200),
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    rows = audit_log_service.list_entries(
        db, university_id=caller.university_id, election_id=election_id,
        before_id=before_id, limit=limit)
    return {
        "entries": [{
            "id": r.id, "action": r.action,
            "election_id": str(r.election_id) if r.election_id else None,
            "actor_id": str(r.actor_id) if r.actor_id else None,
            "detail": r.detail, "created_at": r.created_at.isoformat(),
        } for r in rows],
        "next_before_id": rows[-1].id if len(rows) == limit else None,
    }
