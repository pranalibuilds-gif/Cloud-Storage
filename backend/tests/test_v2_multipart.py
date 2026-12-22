from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from app.integrations.storage import ObjectMetadata, StorageError

API = "/api/v1"
AUTH = f"{API}/auth"
MULTIPART = f"{API}/files/multipart"
ORIGIN = "http://localhost:5173"


class MultipartFakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.abort_failures: set[str] = set()
        self.completed_etags: dict[str, str] = {}

    async def create_multipart_upload(self, storage_key: str, content_type: str) -> str:
        return f"upload-{uuid4().hex}"

    def generate_presigned_part_url(
        self,
        storage_key: str,
        upload_id: str,
        part_number: int,
        expires_in: int = 900,
    ) -> str:
        return f"https://storage.test/{upload_id}/{part_number}"

    async def complete_multipart_upload(
        self,
        storage_key: str,
        upload_id: str,
        parts: list[dict[str, object]],
    ) -> str:
        size = sum(int(part.get("Size", 104857601)) for part in parts)
        self.objects[storage_key] = b"x" * size
        return '"completed-etag"'

    async def abort_multipart_upload(self, storage_key: str, upload_id: str) -> bool:
        if upload_id in self.abort_failures:
            raise StorageError("simulated abort failure")
        self.objects.pop(storage_key, None)
        return True

    async def head_object(self, storage_key: str) -> ObjectMetadata | None:
        data = self.objects.get(storage_key)
        if data is None:
            return None
        return ObjectMetadata(content_length=len(data), etag='"completed-etag"')

    async def delete_object(self, storage_key: str) -> bool:
        self.objects.pop(storage_key, None)
        return True


@pytest_asyncio.fixture
async def multipart_client(monkeypatch):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "a" * 32)
    monkeypatch.setenv("JWT_REFRESH_SECRET", "b" * 32)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    from app.integrations.storage import get_storage_client
    from app.main import app

    storage = MultipartFakeStorage()
    app.dependency_overrides[get_storage_client] = lambda: storage
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield client, storage
    finally:
        app.dependency_overrides.pop(get_storage_client, None)


async def _register(client: httpx.AsyncClient) -> dict[str, str]:
    csrf = await client.get(f"{AUTH}/csrf")
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}
    response = await client.post(
        f"{AUTH}/register",
        headers=headers,
        json={
            "email": f"multipart-{uuid4().hex}@example.com",
            "password": "Correct horse battery staple",
        },
    )
    assert response.status_code == 201, response.text
    csrf = await client.get(f"{AUTH}/csrf")
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}


@pytest.mark.asyncio
async def test_multipart_init_part_complete_and_abort(multipart_client):
    client, storage = multipart_client
    headers = await _register(client)

    initialized = await client.post(
        f"{MULTIPART}/init",
        headers=headers,
        json={
            "filename": "large.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 104857601,
        },
    )
    assert initialized.status_code == 201, initialized.text
    upload_id = initialized.json()["upload_id"]

    part_url = await client.post(
        f"{MULTIPART}/{upload_id}/part-url",
        headers=headers,
        json={"part_number": 1},
    )
    assert part_url.status_code == 200, part_url.text
    assert upload_id in part_url.json()["url"]

    completed = await client.post(
        f"{MULTIPART}/{upload_id}/complete",
        headers=headers,
        json={"parts": [{"PartNumber": 1, "ETag": '"one-etag"'}]},
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["file"]["status"] == "active"

    active_usage = await client.get(f"{AUTH}/me")
    assert active_usage.json()["used_bytes"] == 104857601

    aborted_init = await client.post(
        f"{MULTIPART}/init",
        headers=headers,
        json={
            "filename": "abort.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 104857601,
        },
    )
    assert aborted_init.status_code == 201
    aborted_id = aborted_init.json()["upload_id"]
    storage.abort_failures.add(aborted_id)

    failed_abort = await client.post(
        f"{MULTIPART}/{aborted_id}/abort",
        headers=headers,
    )
    assert failed_abort.status_code == 502
