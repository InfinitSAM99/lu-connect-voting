"""
Pydantic schemas for Election and ElectionPosition management.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


ElectionStatus = Literal[
    "draft", "nominations", "scheduled", "voting", "closed", "certified", "archived"
]


class ElectionCreateRequest(BaseModel):
    name: str = Field(..., min_length=3, max_length=200)
    description: str | None = Field(None, max_length=2000)
    starts_at: datetime | None = Field(None, description="When voting opens (UTC).")
    ends_at: datetime | None = Field(None, description="When voting closes (UTC).")

    @model_validator(mode="after")
    def validate_dates(self) -> "ElectionCreateRequest":
        if self.starts_at and self.ends_at:
            if self.ends_at <= self.starts_at:
                raise ValueError("ends_at must be after starts_at")
        return self


class ElectionUpdateStatusRequest(BaseModel):
    status: ElectionStatus = Field(..., description="The new status. Must be a valid transition.")


class ElectionPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    university_id: UUID
    name: str
    description: str | None
    status: ElectionStatus
    starts_at: datetime | None
    ends_at: datetime | None
    created_at: datetime


class PositionCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=150)
    description: str | None = Field(None, max_length=2000)
    display_order: int = Field(..., ge=1, description="1 is the top position (e.g., President).")
    candidate_slots: int = Field(20, ge=1, description="Initial slots (e.g., 20). Admins can add more later.")
    is_required: bool = True


class PositionPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    election_id: UUID
    title: str
    description: str | None
    display_order: int
    candidate_slots: int
    is_required: bool
    created_at: datetime


class ElectionDetailResponse(ElectionPublic):
    positions: list[PositionPublic] = Field(default_factory=list)
