"""
Student CSV import logic.

Responsibilities:
1. Parse an uploaded CSV file.
2. Validate headers.
3. Validate each row using Pydantic.
4. Hash the ID number (if present).
5. Insert into the database, handling uniqueness conflicts gracefully.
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

    @property
    def error_count(self) -> int:
        return len(self.errors)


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
    # We read the whole file into memory. For a CSV of 10,000 rows, this is ~1MB. Safe.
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

    # 3. Process rows
    total_rows = 0
    success_count = 0
    errors: list[ImportErrorDetail] = []
    created_members: list[UniversityMember] = []
    
    # Batch insert preparation
    # We will collect valid members and check against the DB in chunks
    # to avoid N+1 queries.
    
    for row_num, row in enumerate(reader, start=2):  # start=2 because header is row 1
        total_rows += 1
        
        try:
            # Clean the row data
            cleaned = {k: v.strip() if isinstance(v, str) and v.strip() else None for k, v in row.items()}
            # Fix empty string to None for optional fields
            for k in ["id_number", "profile_picture_url"]:
                if k in cleaned and cleaned[k] == "":
                    cleaned[k] = None
            
            # Pydantic validation
            data = CsvRowSchema(**cleaned)
            
            # Check for existing student in this university
            existing = session.execute(
                select(UniversityMember).where(
                    UniversityMember.university_id == university_id,
                    (UniversityMember.email == data.email) | 
                    (UniversityMember.admission_number == data.admission_number)
                )
            ).scalar_one_or_none()
            
            if existing:
                if existing.email == data.email:
                    raise ValueError(f"Email {data.email} is already registered.")
                if existing.admission_number == data.admission_number:
                    raise ValueError(f"Admission number {data.admission_number} is already registered.")
            
            # Hash ID number if provided
            id_hash = security.hash_secret(data.id_number) if data.id_number else None
            
            # Create the member
            member = UniversityMember(
                id=uuid.uuid4(),
                university_id=university_id,
                email=data.email.lower(),
                full_name=data.full_name,
                role="student",
                status="pending",
                is_founding_admin=False,
                admission_number=data.admission_number,
                id_number_hash=id_hash,
                course=data.course,
                profile_picture_url=data.profile_picture_url,
            )
            session.add(member)
            session.flush() # Catch unique constraint violations immediately
            success_count += 1
            created_members.append(member)
            
        except ValidationError as e:
            # Extract a clean error message from Pydantic
            error_msg = ", ".join(f"{err['loc'][0]}: {err['msg']}" for err in e.errors())
            errors.append(ImportErrorDetail(row_number=row_num, reason=error_msg))
        except ValueError as e:
            errors.append(ImportErrorDetail(row_number=row_num, reason=str(e)))
        except IntegrityError as e:
            # Catch database-level unique constraints we didn't catch in Python
            session.rollback() # We must rollback the specific failed insert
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
    dev_mode = not settings.LU_RESEND_API_KEY
    for member in created_members:
        try:
            token = student_auth_service.issue_activation_token(
                session, member_id=member.id
            )
            if dev_mode:
                result.activation_tokens.append((member.id, member.email, token))
        except student_auth_service.StudentAuthError as e:
            # Should be impossible here (we just created the member as
            # pending student), but log and skip if it happens.
            logger.warning(
                "Could not issue activation token for %s: %s", member.email, e
            )

    return result
