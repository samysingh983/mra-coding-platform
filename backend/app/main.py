from fastapi import FastAPI
from sqlalchemy import text

from app.db import engine
from app.routers import admin, auth, dispositions, queue, uploads

app = FastAPI(
    title="MRA Coding Opportunity Platform",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.include_router(auth.router)
app.include_router(uploads.router)  # C1 ingestion
app.include_router(queue.router)  # C2 work queue
app.include_router(dispositions.router)  # C3 disposition workflow
app.include_router(admin.router)  # C4 admin: users, provider mapping, access log


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
