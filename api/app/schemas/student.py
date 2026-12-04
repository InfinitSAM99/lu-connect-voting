"""
Pydantic schemas for student imports and profiles.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ImportErrorDetail(BaseModel):
    row_number: int = Field(..., description="1-based row index in the CSV (header is row 1, so first data row is row 2).")
    reason: str = Field(..., description="Human-readable reason for the failure.")


class ActivationTokenPreview(BaseModel):
    """Dev-mode only: preview of an activation token. Never returned in production."""
    member_id: UUID
    email: str
    token: str = Field(..., description="Dev-mode only: the plaintext activation token.")


class ImportResponse(BaseModel):
    batch_id: UUID
    total_rows: int
    success_count: int
    error_count: int
    emails_queued: int = 0  # activation emails queued after commit
    errors: list[ImportErrorDetail] = Field(default_factory=list)
    # Dev-mode only: when Resend API key is absent, this contains activation
    # tokens so the admin can test the activation flow without email.
    # In production (Resend configured), this will always be an empty list.
    activation_tokens: list[ActivationTokenPreview] = Field(
        default_factory=list,
        description="Dev-mode only: plaintext activation tokens for testing. Empty in production.",
    )


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100, description="A label, e.g. 'JKUAT ERP System'.")


class ApiKeyCreateResponse(BaseModel):
    id: UUID
    name: str
    api_key: str = Field(..., description="The plaintext API key. Shown ONLY once, never stored.")
    created_at: datetime


class ApiKeyPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: UUID
    name: str
    created_at: datetime
    revoked_at: datetime | None


class ResendActivationResponse(BaseModel):
    member_id: UUID
    email: str
    delivery_mode: Literal["resend", "dev_log"] = Field(
        ...,
        description="'resend' = real email sent; 'dev_log' = no Resend key, logged only.",
    )
