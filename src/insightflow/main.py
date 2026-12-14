import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from insightflow import ingest
from insightflow.config import settings
from insightflow.db import Dataset, SessionLocal
from insightflow.storage import get_storage

app = FastAPI(title="InsightFlow AI")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.cors_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def session_cookie(request: Request, call_next: Any) -> Response:
    try:
        sid = uuid.UUID(request.cookies.get("session_id", ""))
        new = False
    except ValueError:
        sid, new = uuid.uuid4(), True
    request.state.session_id = sid
    response: Response = await call_next(request)
    if new:
        response.set_cookie("session_id", str(sid), httponly=True, samesite="lax")
    return response


async def get_db() -> Any:
    async with SessionLocal() as session:
        yield session


class DatasetOut(BaseModel):
    dataset_id: uuid.UUID
    cached: bool
    profile: dict[str, Any]


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/datasets", response_model=DatasetOut)
async def upload_dataset(
    file: UploadFile, request: Request, db: AsyncSession = Depends(get_db)
) -> DatasetOut:
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds {settings.max_upload_mb} MB")
    file_hash = hashlib.sha256(data).hexdigest()
    now = datetime.now(UTC)
    expires_at = now + timedelta(hours=settings.dataset_ttl_hours)

    existing = (
        await db.execute(
            select(Dataset).where(Dataset.file_hash == file_hash, Dataset.expires_at > now).limit(1)
        )
    ).scalar_one_or_none()
    if existing:
        row = Dataset(
            session_id=request.state.session_id,
            file_hash=file_hash,
            storage_key=existing.storage_key,
            row_count=existing.row_count,
            profile=existing.profile,
            schema_card=existing.schema_card,
            expires_at=expires_at,
        )
        cached = True
    else:
        try:
            df = await run_in_threadpool(ingest.load_table, data, file.filename or "")
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        prof = await run_in_threadpool(ingest.profile, df)
        parquet = await run_in_threadpool(ingest.to_parquet_bytes, df)
        key = f"{file_hash}.parquet"
        await get_storage().put(key, parquet)
        local = Path(settings.data_dir) / "parquet" / key
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(parquet)
        row = Dataset(
            session_id=request.state.session_id,
            file_hash=file_hash,
            storage_key=key,
            row_count=prof["row_count"],
            profile=prof,
            schema_card=ingest.schema_card(prof),
            expires_at=expires_at,
        )
        cached = False
    db.add(row)
    await db.commit()
    return DatasetOut(dataset_id=row.id, cached=cached, profile=row.profile)
