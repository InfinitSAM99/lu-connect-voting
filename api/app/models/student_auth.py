"""
Tables for student activation and login via Magic Links.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class StudentAuthToken(Base):
    __tablename__ = "student_auth_tokens"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("university_members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False)
    
    # A token can be for activation (first login) or login (return)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    member = relationship("UniversityMember")

    __table_args__ = (
        CheckConstraint(
            "purpose IN ('activation', 'login')",
            name="ck_student_token_purpose"
        ),
        CheckConstraint("expires_at > created_at", name="ck_student_token_expiry"),
        Index("ix_student_token_member_purpose", "member_id", "purpose"),
    )
