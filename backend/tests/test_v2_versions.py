from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio

from app.integrations.storage import ObjectMetadata, StorageError

API = "/api/v1"
AUTH = f"{API}/auth"
FILES = f"{API}/files"
ORIGIN = "http://localhost:5173"


class VersionFakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_deletes: set[str] = set()
        self.upload_urls: dict[str, str] = {}

    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str:
        url = f"https://storage.test/{uuid4().hex}"
        self.upload_urls[url] = storage_key
        self.objects[storage_key] = b"x" * size_bytes
        return url

    def generate_presigned_get(
        self,
        storage_key: str,
        filename: str,
        mime_type: str,
        inline: bool = False,
        expires_in: int = 300,
    ) -> str:
        return f"https://storage.test/download/{storage_key}"

    async def head_object(self, storage_key: str) -> ObjectMetadata | None:
        data = self.objects.get(storage_key)
        if data is None:
            return None
        return ObjectMetadata(content_length=len(data), etag='"etag"')

    async def delete_object(self, storage_key: str) -> bool:
        if storage_key in self.fail_deletes:
            raise StorageError("simulated version eviction failure")
        self.objects.pop(storage_key, None)
        return True


@pytest_asyncio.fixture
async def version_client(monkeypatch):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "a" * 32)
    monkeypatch.setenv("JWT_REFRESH_SECRET", "b" * 32)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    from app.integrations.storage import get_storage_client
    from app.main import app

    storage = VersionFakeStorage()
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
            "email": f"version-{uuid4().hex}@example.com",
            "password": "Correct horse battery staple",
        },
    )
    assert response.status_code == 201, response.text
    csrf = await client.get(f"{AUTH}/csrf")
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}


async def _init_file(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    response = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={"filename": "base.txt", "mime_type": "text/plain", "size_bytes": 10},
    )
    assert response.status_code == 201, response.text
    file_id = response.json()["file"]["id"]
    complete = await client.post(
        f"{FILES}/{file_id}/complete-upload",
        headers=headers,
    )
    assert complete.status_code == 200
    return file_id


@pytest.mark.asyncio
async def test_versions_keep_five_restore_and_eviction(version_client):
    client, storage = version_client
    headers = await _register(client)
    file_id = await _init_file(client, headers)

    version_ids: list[UUID] = []
    for index in range(6):
        initialized = await client.post(
            f"{FILES}/{file_id}/versions/init",
            headers=headers,
            json={"size_bytes": 10 + index, "mime_type": "text/plain"},
        )
        assert initialized.status_code == 201, initialized.text
        version_id = initialized.json()["version_id"]
        completed = await client.post(
            f"{FILES}/{file_id}/versions/{version_id}/complete",
            headers=headers,
        )
        assert completed.status_code == 200, completed.text
        version_ids.append(UUID(version_id))

    listed = await client.get(f"{FILES}/{file_id}/versions", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 5
    assert listed.json()[0]["version_number"] == 6

    restored = await client.post(
        f"{FILES}/{file_id}/versions/{version_ids[1]}/restore",
        headers=headers,
    )
    assert restored.status_code == 200
    assert restored.json()["size_bytes"] == 11

    usage = await client.get(f"{AUTH}/me")
    assert usage.status_code == 200
    assert usage.json()["used_bytes"] == 65
