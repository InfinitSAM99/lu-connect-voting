"""
Membership, roles, admin invitation codes and admin sessions.

Security notes (enforced at the schema level, implemented at the service layer):

- `university_members.national_id_hash` stores ONLY a one-way hash of the
  student's national ID. The plaintext national ID must NEVER be written to
  the database. Hashing algorithm (e.g. Argon2id with per-row salt encoded
  in the hash string) is decided at the service layer in Milestone 2.
- `admin_invitation_codes.code_hash` stores ONLY a one-way hash of the
  one-time code. The plaintext code is shown once (in the email) and never
  stored.
- `admin_sessions.token_hash` stores ONLY a one-way hash of the session
  token. The plaintext token is returned to the client once and never
  stored.
- All hash columns are TEXT (not VARCHAR) because Argon2id hashes exceed
  typical VARCHAR limits and their length is fixed per algorithm version.
- No hash column has a default value. Callers MUST supply a hash explicitly.
  This makes it impossible for the database to silently accept a plaintext
  value by accident.
"""
import uuid

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class UniversityMember(Base):
    __tablename__ = "university_members"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    university_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("universities.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    is_founding_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )

    # Student-only fields. NULL for admins.
    national_id_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    admission_number: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        CheckConstraint("role IN ('admin', 'student')", name="ck_member_role"),
        CheckConstraint(
            "status IN ('pending', 'active', 'revoked')",
            name="ck_member_status",
        ),
        # A founding admin must be an admin.
        CheckConstraint(
            "NOT is_founding_admin OR role = 'admin'",
            name="ck_member_founding_admin_is_admin",
        ),
        # Student fields only make sense for students.
        CheckConstraint(
            "role = 'student' OR (national_id_hash IS NULL AND admission_number IS NULL)",
            name="ck_member_student_fields_only_for_students",
        ),
        # A student row must have both national_id_hash and admission_number.
        CheckConstraint(
            "role <> 'student' OR (national_id_hash IS NOT NULL AND admission_number IS NOT NULL)",
            name="ck_member_student_fields_required",
        ),
        # Unique email per university (admins and students alike).
        Index(
            "uq_member_university_email",
            "university_id",
            "email",
            unique=True,
        ),
        # One student per national ID per university.
        Index(
            "uq_member_university_national_id_hash",
            "university_id",
            "national_id_hash",
            unique=True,
            postgresql_where=text("national_id_hash IS NOT NULL"),
        ),
        # One admission number per university.
        Index(
            "uq_member_university_admission_number",
            "university_id",
            "admission_number",
            unique=True,
            postgresql_where=text("admission_number IS NOT NULL"),
        ),
        # Exactly one founding admin per university.
        Index(
            "uq_member_university_founding_admin",
            "university_id",
            unique=True,
            postgresql_where=text("is_founding_admin = true"),
        ),
    )

    invitation_codes = relationship(
        "AdminInvitationCode",
        back_populates="member",
        passive_deletes=True,
    )
    sessions = relationship(
        "AdminSession",
        back_populates="member",
        passive_deletes=True,
    )


class AdminInvitationCode(Base):
    __tablename__ = "admin_invitation_codes"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("university_members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # One-way hash of the plaintext code. Never store plaintext.
    code_hash: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    member = relationship("UniversityMember", back_populates="invitation_codes")

    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_code_expiry_after_creation"),
        Index("ix_code_member_unconsumed", "member_id", "consumed_at"),
    )


class AdminSession(Base):
    __tablename__ = "admin_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("university_members.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # One-way hash of the plaintext session token. Never store plaintext.
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    device_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    member = relationship("UniversityMember", back_populates="sessions")

    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_session_expiry_after_creation"),
        Index("ix_session_member_expires", "member_id", "expires_at"),
    )
