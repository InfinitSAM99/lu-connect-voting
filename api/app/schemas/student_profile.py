"""Schemas for the student self-service profile endpoints."""
from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StudentProfile(BaseModel):
    """What a student sees about themselves. Never includes id_number_hash."""
    id: UUID
    university_id: UUID
    university_name: str
    email: str
    full_name: str
    admission_number: str | None
    course: str | None
    profile_picture_url: str | None


class StudentProfileUpdate(BaseModel):
    """
    Fields a student may change. Everything else (name, email,
    admission number, ID) is admin-controlled via CSV import, so any
    other field is rejected with 422.
    """
    model_config = ConfigDict(extra="forbid")

    course: str | None = Field(default=None, max_length=120)
    profile_picture_url: str | None = Field(default=None, max_length=500)

    @field_validator("course")
    @classmethod
    def _clean_course(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("course cannot be empty")
        return v

    @field_validator("profile_picture_url")
    @classmethod
    def _check_picture_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if (
            not v.startswith("https://")
            or len(v) <= len("https://")
            or any(c.isspace() for c in v)
        ):
            raise ValueError("profile_picture_url must be an https:// URL")
        return v
