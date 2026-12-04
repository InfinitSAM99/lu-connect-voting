"""
Student management endpoints.
"""
import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.api.database import get_db
from app.api.deps import CurrentMember, require_admin
from app.schemas.student import ActivationTokenPreview, ImportResponse
from app.services.email_service import (
    EmailDeliveryError,
    send_student_magic_link,
)
from app.services.student_import_service import process_student_csv

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/students", tags=["students"])


def _send_activation_emails(items: list[tuple]) -> None:
    """
    Background task: email each new student their activation token.
    Runs after the import has committed. One failure never stops the
    rest; failures are logged (member id only, never the token).
    """
    for member_id, email, token in items:
        try:
            send_student_magic_link(
                to_email=email, token=token, purpose="activation"
            )
        except EmailDeliveryError:
            logger.error("Activation email failed for member=%s", member_id)
        except Exception:
            logger.exception(
                "Unexpected error emailing activation to member=%s", member_id
            )


@router.post(
    "/import",
    response_model=ImportResponse,
    status_code=status.HTTP_200_OK,
    summary="Upload a CSV of students",
    description=(
        "Admin-only. Parses the CSV, validates rows, hashes ID numbers, "
        "and creates pending student accounts. Returns a summary of the operation. "
        "Partial success is possible: valid rows succeed, invalid rows are reported in `errors`."
    ),
)
def import_students_route(
    file: Annotated[UploadFile, File(description="The CSV file to upload.")],
    background_tasks: BackgroundTasks,
    caller: CurrentMember = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ImportResponse:
    
    # 1. Basic file validation
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_file", "message": "Only .csv files are allowed."},
        )
        
    # 2. Parse and process
    try:
        result = process_student_csv(
            db,
            university_id=caller.university_id,
            uploaded_by=caller.id,
            filename=file.filename,
            file_stream=file.file,
        )
        db.commit()
    except ValueError as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_csv", "message": str(e)},
        )
    except Exception as e:
        db.rollback()
        logger.error("Student import failed unexpectedly: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "import_failed", "message": "Internal server error during import."},
        )

    # 3. Email activation links now that the import is committed
    background_tasks.add_task(_send_activation_emails, list(result.issued_tokens))

    # 4. Return summary
    return ImportResponse(
        batch_id=result.batch_id,
        total_rows=result.total,
        success_count=result.success,
        error_count=result.error_count,
        emails_queued=len(result.issued_tokens),
        errors=result.errors,
        activation_tokens=[
            ActivationTokenPreview(member_id=mid, email=em, token=tok)
            for mid, em, tok in result.activation_tokens
        ],
    )
