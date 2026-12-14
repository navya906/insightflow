import os
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from insightflow.db import Base
from insightflow.main import app, get_db

needs_db = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)


async def test_healthz() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/healthz")
    assert r.json() == {"status": "ok"}
    assert "session_id" in r.cookies


@needs_db
async def test_upload_twice_is_cached() -> None:
    engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def override() -> AsyncIterator[AsyncSession]:
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = override
    csv = b"a,b\n1,x\n2,y\n3,x\n"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r1 = await c.post("/datasets", files={"file": ("t.csv", csv)})
        r2 = await c.post("/datasets", files={"file": ("t.csv", csv)})
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["cached"] is False and r2.json()["cached"] is True
    assert r1.json()["profile"] == r2.json()["profile"]
    assert r1.json()["dataset_id"] != r2.json()["dataset_id"]
    app.dependency_overrides.clear()
    await engine.dispose()
