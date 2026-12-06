"""
Voting tables. Ballots carry no voter and no timestamp, on purpose.
"""
import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime, ForeignKey, LargeBinary, PrimaryKeyConstraint, SmallInteger,
    String, Text, Uuid, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ElectionKey(Base):
    __tablename__ = "election_keys"

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("elections.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    public_key: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    tested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    test_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Trustee signing keys, put on file with the key and locked with it.
    ceremony: Mapped[str | None] = mapped_column(Text, nullable=True)
    trustee_signing_keys: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class VoterParticipation(Base):
    __tablename__ = "voter_participation"

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("elections.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    member_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("university_members.id", ondelete="RESTRICT"),
        primary_key=True,
    )


class Ballot(Base):
    __tablename__ = "ballots"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("elections.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    receipt_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class TrusteeSignature(Base):
    """A verified trustee signature. Append-only. `subject` is the hex
    fingerprint that was signed (the key fingerprint, or the observer
    fingerprint at close), so a signature never counts for another value."""
    __tablename__ = "trustee_signatures"

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("elections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    trustee: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    subject: Mapped[str] = mapped_column(String(64), nullable=False)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        PrimaryKeyConstraint("election_id", "kind", "trustee", "subject"),
    )


class ElectionResult(Base):
    """A submitted tally result (totals only). Append-only. Trustees sign its
    digest; certification needs two signatures on one digest."""
    __tablename__ = "election_results"

    election_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("elections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    digest: Mapped[str] = mapped_column(Text, nullable=False)
    result: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (PrimaryKeyConstraint("election_id", "digest"),)
