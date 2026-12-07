"""Public, rate-limited: the list of universities for the login picker."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.services.rate_limit_service import rate_limit

router = APIRouter(prefix="/universities", tags=["universities"])


class UniversityPublic(BaseModel):
    name: str
    slug: str


@router.get(
    "",
    dependencies=[Depends(rate_limit("university_list", 30, 60))],
    response_model=list[UniversityPublic],
    summary="Universities a student can pick at login (name and slug only)",
)
def list_universities_route(db: Session = Depends(get_db)) -> list[UniversityPublic]:
    rows = db.execute(text("SELECT name, slug FROM public_university_list()")).all()
    return [UniversityPublic(name=r[0], slug=r[1]) for r in rows]
