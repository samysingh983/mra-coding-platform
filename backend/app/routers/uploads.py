"""CSV upload (admin only) and upload history. Ingestion rules live in services/ingestion.py."""

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.db import get_db
from app.deps import require_admin
from app.models import UploadBatch, UploadRowError, User
from app.schemas.uploads import (
    RowErrorOut,
    UploadBatchOut,
    UploadDetailOut,
    UploaderOut,
    UploadHistoryOut,
    UploadResultOut,
)
from app.services import ingestion
from app.services.audit import log_access

router = APIRouter(prefix="/api/uploads", tags=["uploads"])

ROW_ERROR_PREVIEW = 200  # the upload response stays small; the batch detail endpoint has every error


@router.post("", response_model=UploadResultOut)
def upload_file(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> UploadResultOut:
    filename = _safe_filename(file.filename)
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    content = file.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"File is larger than the {get_settings().max_upload_mb} MB limit."
        )

    try:
        result = ingestion.ingest_csv(db, user, filename, content)
    except ingestion.FileRejected as exc:
        _record_failure(db, user, filename, content, str(exc), request)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    except Exception:
        # Roll back every partially loaded row, but keep a trace of the attempt in the history.
        _record_failure(db, user, filename, content, "Unexpected server error; no rows were loaded.", request)
        raise

    batch = result.batch
    log_access(db, user, "upload_file", "upload_batch", str(batch.id), request, details=_counts(batch))
    db.commit()
    return UploadResultOut(
        **_batch_out(batch).model_dump(),
        row_errors=[RowErrorOut(**vars(e)) for e in result.row_errors[:ROW_ERROR_PREVIEW]],
        row_errors_total=len(result.row_errors),
    )


@router.get("", response_model=UploadHistoryOut)
def list_uploads(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> UploadHistoryOut:
    batches = db.scalars(
        select(UploadBatch)
        .options(selectinload(UploadBatch.uploader))
        .order_by(UploadBatch.uploaded_at.desc(), UploadBatch.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(UploadBatch)) or 0
    return UploadHistoryOut(items=[_batch_out(b) for b in batches], total=total)


@router.get("/{batch_id}", response_model=UploadDetailOut)
def get_upload(
    batch_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_admin),
) -> UploadDetailOut:
    batch = db.get(UploadBatch, batch_id)
    if batch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload not found")
    errors = db.scalars(
        select(UploadRowError).where(UploadRowError.batch_id == batch_id).order_by(UploadRowError.row_number)
    ).all()
    # Rejected rows carry raw member data (PHI), so viewing them is logged.
    log_access(db, user, "view_upload_batch", "upload_batch", str(batch_id), request)
    db.commit()
    return UploadDetailOut(
        **_batch_out(batch).model_dump(),
        row_errors=[RowErrorOut(row_number=e.row_number, error=e.error, raw_row=e.raw_row) for e in errors],
    )


def _record_failure(db: Session, user: User, filename: str, content: bytes, message: str, request: Request) -> None:
    db.rollback()
    batch = ingestion.record_failed_batch(db, user, filename, content, message)
    log_access(
        db, user, "upload_file", "upload_batch", str(batch.id), request, details={"status": "failed", "error": message}
    )
    db.commit()


def _safe_filename(name: str | None) -> str:
    """Keep only the base name (some browsers send a full client path) and fit the column."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return (base or "upload.csv")[:512]


def _counts(batch: UploadBatch) -> dict:
    return {
        "filename": batch.filename,
        "total_rows": batch.total_rows,
        "new_opportunities": batch.new_opportunities,
        "merged_rows": batch.merged_rows,
        "duplicate_rows": batch.duplicate_rows,
        "rejected_rows": batch.rejected_rows,
    }


def _batch_out(batch: UploadBatch) -> UploadBatchOut:
    return UploadBatchOut(
        id=batch.id,
        filename=batch.filename,
        uploaded_at=batch.uploaded_at,
        uploaded_by=UploaderOut(id=batch.uploader.id, full_name=batch.uploader.full_name, email=batch.uploader.email),
        status=batch.status,
        total_rows=batch.total_rows,
        new_opportunities=batch.new_opportunities,
        merged_rows=batch.merged_rows,
        duplicate_rows=batch.duplicate_rows,
        rejected_rows=batch.rejected_rows,
        error_message=batch.error_message,
        warnings=list(batch.warnings or []),
    )
