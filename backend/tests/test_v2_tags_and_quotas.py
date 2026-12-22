from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from app.integrations.storage import ObjectMetadata

API = "/api/v1"
AUTH = f"{API}/auth"
FILES = f"{API}/files"
TAGS = f"{API}/tags"
QUOTAS = f"{API}/quotas"
ORIGIN = "http://localhost:5173"


@pytest_asyncio.fixture
async def phase4_client(monkeypatch):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "a" * 32)
    monkeypatch.setenv("JWT_REFRESH_SECRET", "b" * 32)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    from app.integrations.storage import get_storage_client
    from app.main import app

    class FakeStorage:
        def __init__(self) -> None:
            self.objects: dict[str, bytes] = {}

        def generate_presigned_put(self, storage_key, content_type, size_bytes, expires_in=900):
            self.objects[storage_key] = b"x" * size_bytes
            return f"https://storage.test/{storage_key}"

        async def head_object(self, storage_key):
            data = self.objects.get(storage_key)
            if data is None:
                return None
            return ObjectMetadata(content_length=len(data), etag='"etag"')

        def generate_presigned_get(self, *args, **kwargs):
            return "https://storage.test/download"

        async def delete_object(self, storage_key):
            self.objects.pop(storage_key, None)
            return True

    storage = FakeStorage()
    app.dependency_overrides[get_storage_client] = lambda: storage

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_storage_client, None)


async def _register(client: httpx.AsyncClient) -> dict[str, str]:
    csrf = await client.get(f"{AUTH}/csrf")
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}
    response = await client.post(
        f"{AUTH}/register",
        headers=headers,
        json={
            "email": f"phase4-{uuid4().hex}@example.com",
            "password": "Correct horse battery staple",
        },
    )
    assert response.status_code == 201, response.text
    csrf = await client.get(f"{AUTH}/csrf")
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}


@pytest.mark.asyncio
async def test_tag_crud_attach_filter_and_quota_bounds(phase4_client):
    client = phase4_client
    headers = await _register(client)

    created = await client.post(
        f"{TAGS}",
        headers=headers,
        json={"name": "Reports"},
    )
    assert created.status_code == 201, created.text
    tag_id = created.json()["id"]

    duplicate = await client.post(
        f"{TAGS}",
        headers=headers,
        json={"name": " reports "},
    )
    assert duplicate.status_code == 409

    initialized = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={"filename": "report.txt", "mime_type": "text/plain", "size_bytes": 25},
    )
    assert initialized.status_code == 201
    file_id = initialized.json()["file"]["id"]
    completed = await client.post(
        f"{FILES}/{file_id}/complete-upload",
        headers=headers,
    )
    assert completed.status_code == 200

    attached = await client.post(
        f"{TAGS}/files/{file_id}/attach",
        headers=headers,
        json={"tag_id": tag_id},
    )
    assert attached.status_code == 200

    filtered = await client.get(
        f"{TAGS}/filter/files",
        headers=headers,
        params={"tag_id": tag_id},
    )
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()] == [file_id]

    quota = await client.get(f"{QUOTAS}/me", headers=headers)
    assert quota.status_code == 200
    assert quota.json()["used_bytes"] == 25

    unsafe = await client.patch(
        f"{QUOTAS}/me",
        headers=headers,
        json={"quota_limit_bytes": 24},
    )
    assert unsafe.status_code == 409

    safe = await client.patch(
        f"{QUOTAS}/me",
        headers=headers,
        json={"quota_limit_bytes": 25},
    )
    assert safe.status_code == 200
