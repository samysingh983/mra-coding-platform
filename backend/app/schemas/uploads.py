from datetime import datetime

from pydantic import BaseModel


class UploaderOut(BaseModel):
    id: int
    full_name: str
    email: str


class RowErrorOut(BaseModel):
    row_number: int  # 1-based data row (header excluded)
    error: str
    raw_row: dict


class UploadBatchOut(BaseModel):
    """One upload-history entry."""

    id: int
    filename: str
    uploaded_at: datetime
    uploaded_by: UploaderOut
    status: str  # completed | failed
    total_rows: int
    new_opportunities: int
    merged_rows: int
    duplicate_rows: int
    rejected_rows: int
    error_message: str | None
    warnings: list[str]  # stored on the batch, so history shows them too


class UploadResultOut(UploadBatchOut):
    """Response to an upload: the batch summary plus what the admin should look at."""

    row_errors: list[RowErrorOut]  # first ROW_ERROR_PREVIEW errors; GET /api/uploads/{id} has all
    row_errors_total: int


class UploadDetailOut(UploadBatchOut):
    row_errors: list[RowErrorOut]  # all of them, by row number


class UploadHistoryOut(BaseModel):
    items: list[UploadBatchOut]
    total: int
