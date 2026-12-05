"""
Student CSV import logic.

Responsibilities:
1. Parse an uploaded CSV file.
2. Validate headers.
3. Validate each row using Pydantic.
4. Hash the ID number (if present).
5. Insert into the database, handling uniqueness conflicts gracefully.

Each row is inserted inside its own savepoint, so a database error on
one row rolls back only that row and never discards earlier good rows.
"""
from __future__ import annotations

import csv
import io
import logging
import uuid
from typing import BinaryIO

from pydantic import BaseModel, EmailStr, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import settings
from app.services import student_auth_service
from app.models.integration import StudentImportBatch
from app.models.membership import UniversityMember
from app.schemas.student import ImportErrorDetail

logger = logging.getLogger(__name__)


class CsvRowSchema(BaseModel):
    """The expected shape of a row in the CSV."""
    admission_number: str
    full_name: str
    email: EmailStr
    course: str
    id_number: str | None = None
    profile_picture_url: str | None = None


REQUIRED_HEADERS = {"admission_number", "full_name", "email", "course"}


class StudentImportResult:
    def __init__(self, batch_id: uuid.UUID, total: int, success: int, errors: list[ImportErrorDetail]):
        self.batch_id = batch_id
        self.total = total
        self.success = success
        self.errors = errors
        self.activation_tokens: list[tuple[uuid.UUID, str, str]] = []  # (member_id, email, token)
        # Every token issued by this import, in dev AND production.
        # The route emails these after commit. Never put in a response.
        self.issued_tokens: list[tuple[uuid.UUID, str, str]] = []

    @property
    def error_count(self) -> int:
        return len(self.errors)


def _find_existing(
    session: Session,
    *,
    university_id: uuid.UUID,
    email: str,
    admission_number: str,
    id_hash: str | None = None,
) -> UniversityMember | None:
    """First member of this university with the same email or admission number."""
    match = (UniversityMember.email == email) | (
        UniversityMember.admission_number == admission_number
    )
    if id_hash is not None:
        match = match | (UniversityMember.id_number_hash == id_hash)
    return session.execute(
        select(UniversityMember).where(
            UniversityMember.university_id == university_id, match
        )
    ).scalars().first()


def process_student_csv(
    session: Session,
    *,
    university_id: uuid.UUID,
    uploaded_by: uuid.UUID,
    filename: str,
    file_stream: BinaryIO,
) -> StudentImportResult:
    """
    Parses the CSV, validates rows, inserts valid students.
    Returns a summary of the operation.
    """
    # 1. Read and decode the file
    try:
        content = file_stream.read().decode("utf-8-sig")  # utf-8-sig handles Excel BOM
    except UnicodeDecodeError:
        raise ValueError("File must be UTF-8 encoded text.")

    reader = csv.DictReader(io.StringIO(content))

    # 2. Validate headers
    if reader.fieldnames is None:
        raise ValueError("CSV file is empty or missing headers.")

    actual_headers = set(reader.fieldnames)
    if not REQUIRED_HEADERS.issubset(actual_headers):
        missing = REQUIRED_HEADERS - actual_headers
        raise ValueError(f"CSV is missing required columns: {', '.join(missing)}")

    if "id_number" in actual_headers:
        security.require_id_hash_secret()

    # 3. Process rows
    total_rows = 0
    success_count = 0
    errors: list[ImportErrorDetail] = []
    created_members: list[UniversityMember] = []

    for row_num, row in enumerate(reader, start=2):  # start=2 because header is row 1
        total_rows += 1

        try:
            # Clean the row data
            cleaned = {k: v.strip() if isinstance(v, str) and v.strip() else None for k, v in row.items()}
            for k in ["id_number", "profile_picture_url"]:
                if k in cleaned and cleaned[k] == "":
                    cleaned[k] = None

            # Pydantic validation
            data = CsvRowSchema(**cleaned)

            # Emails are stored lowercased, so compare lowercased.
            email = str(data.email).lower()

            id_hash = (
                security.hash_id_number(data.id_number, university_id)
                if data.id_number
                else None
            )

            existing = _find_existing(
                session,
                university_id=university_id,
                email=email,
                admission_number=data.admission_number,
                id_hash=id_hash,
            )
            if existing:
                if existing.email == email:
                    raise ValueError(f"Email {data.email} is already registered.")
                if existing.admission_number == data.admission_number:
                    raise ValueError(
                        f"Admission number {data.admission_number} is already registered."
                    )
                raise ValueError("ID number is already registered.")


            member = UniversityMember(
                id=uuid.uuid4(),
                university_id=university_id,
                email=email,
                full_name=data.full_name,
                role="student",
                status="pending",
                is_founding_admin=False,
                admission_number=data.admission_number,
                id_number_hash=id_hash,
                course=data.course,
                profile_picture_url=data.profile_picture_url,
            )
            # Savepoint: if the flush fails, only this row is rolled back.
            with session.begin_nested():
                session.add(member)
                session.flush()
            success_count += 1
            created_members.append(member)

        except ValidationError as e:
            error_msg = ", ".join(f"{err['loc'][0]}: {err['msg']}" for err in e.errors())
            errors.append(ImportErrorDetail(row_number=row_num, reason=error_msg))
        except ValueError as e:
            errors.append(ImportErrorDetail(row_number=row_num, reason=str(e)))
        except IntegrityError:
            # Database-level unique constraint we didn't catch in Python.
            # The savepoint already rolled back this row only.
            errors.append(ImportErrorDetail(row_number=row_num, reason="Database uniqueness violation."))
        except Exception as e:
            errors.append(ImportErrorDetail(row_number=row_num, reason=f"Unexpected error: {str(e)}"))

    # 4. Record the batch
    batch = StudentImportBatch(
        id=uuid.uuid4(),
        university_id=university_id,
        uploaded_by=uploaded_by,
        filename=filename,
        total_rows=total_rows,
        success_count=success_count,
        error_count=len(errors),
    )
    session.add(batch)
    session.flush()

    result = StudentImportResult(
        batch_id=batch.id,
        total=total_rows,
        success=success_count,
        errors=errors,
    )

    # Generate activation tokens for every successfully-created student.
    # In dev mode (no Resend API key), we return the plaintext tokens in
    # the response so the admin can test the flow. In production, they
    # will be emailed instead and never appear in the response.
    dev_mode = settings.LU_ENV != "production" and not settings.LU_RESEND_API_KEY
    for member in created_members:
        try:
            token = student_auth_service.issue_activation_token(
                session, member_id=member.id
            )
            result.issued_tokens.append((member.id, member.email, token))
            if dev_mode:
                result.activation_tokens.append((member.id, member.email, token))
        except student_auth_service.StudentAuthError as e:
            # Should be impossible here (we just created the member as
            # a pending student), but log and skip if it happens.
            logger.warning(
                "Could not issue activation token for %s: %s", member.email, e
            )

    return result
