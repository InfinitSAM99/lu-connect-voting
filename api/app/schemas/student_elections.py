"""Schemas for the student-facing election list and ballot view."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class BallotCandidate(BaseModel):
    id: UUID
    candidate_number: int
    full_name: str
    manifesto: str | None
    photo_url: str | None


class BallotPosition(BaseModel):
    id: UUID
    title: str
    description: str | None
    display_order: int
    is_required: bool
    candidates: list[BallotCandidate]


class StudentElectionSummary(BaseModel):
    id: UUID
    name: str
    description: str | None
    status: str
    starts_at: datetime | None
    ends_at: datetime | None
    # True once THIS student has voted. It says nothing about which ballot.
    has_voted: bool
    # Advisory (status, database time and has_voted). The vote endpoint
    # still makes the real decision.
    can_vote: bool


class StudentElectionDetail(StudentElectionSummary):
    positions: list[BallotPosition]
