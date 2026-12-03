"""
Pydantic schemas for Candidate management.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CandidateStatus = Literal["pending", "approved", "rejected", "withdrawn"]


class CandidateCreateRequest(BaseModel):
    candidate_number: int = Field(..., ge=1, description="Ballot number within the position.")
    full_name: str = Field(..., min_length=2, max_length=200)
    manifesto: str | None = Field(None, max_length=5000)
    photo_url: str | None = Field(None, max_length=2000)


class CandidateStatusUpdateRequest(BaseModel):
    status: Literal["approved", "rejected", "withdrawn"]


class CandidatePublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    position_id: UUID
    candidate_number: int
    full_name: str
    manifesto: str | None
    photo_url: str | None
    status: CandidateStatus
    created_at: datetime
