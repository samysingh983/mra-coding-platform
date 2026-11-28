from fastapi import FastAPI
from sqlalchemy import text

from app.db import engine

app = FastAPI(
    title="MRA Coding Opportunity Platform",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


@app.get("/api/health", tags=["meta"])
def health() -> dict:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
