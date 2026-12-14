from pathlib import Path
from typing import Protocol

import httpx

from insightflow.config import settings


class Storage(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...
    async def get(self, key: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root

    async def put(self, key: str, data: bytes) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    async def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()


class SupabaseStorage:
    def __init__(self, url: str, service_key: str, bucket: str) -> None:
        self.url = f"{url.rstrip('/')}/storage/v1/object/{bucket}"
        self.headers = {"Authorization": f"Bearer {service_key}"}

    async def put(self, key: str, data: bytes) -> None:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(
                f"{self.url}/{key}", content=data, headers={**self.headers, "x-upsert": "true"}
            )
            r.raise_for_status()

    async def get(self, key: str) -> bytes:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.get(f"{self.url}/{key}", headers=self.headers)
            r.raise_for_status()
            return r.content


def get_storage() -> Storage:
    if settings.storage_backend == "supabase":
        return SupabaseStorage(
            settings.supabase_url, settings.supabase_service_key, settings.supabase_bucket
        )
    return LocalStorage(Path(settings.data_dir) / "objects")
