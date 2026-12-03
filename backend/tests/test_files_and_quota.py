import asyncio
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

API = "/api/v1"
AUTH = f"{API}/auth"
FILES = f"{API}/files"
ORIGIN = "http://localhost:5173"


class FakeStorage:
    def __init__(self) -> None:
        from app.core.config import get_settings
        from app.integrations.storage import S3StorageClient

        self.signer = S3StorageClient(get_settings())
        self.upload_keys: dict[str, str] = {}
        self.objects: dict[str, bytes] = {}
        self.fail_deletes: set[str] = set()

    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str:
        url = self.signer.generate_presigned_put(
            storage_key,
            content_type,
            size_bytes,
            expires_in,
        )
        self.upload_keys[url] = storage_key
        return url

    def generate_presigned_get(
        self,
        storage_key: str,
        filename: str,
        mime_type: str,
        inline: bool = False,
        expires_in: int = 300,
    ) -> str:
        return self.signer.generate_presigned_get(
            storage_key,
            filename,
            mime_type,
            inline,
            expires_in,
        )

    async def simulate_upload(self, upload_url: str, data: bytes) -> None:
        self.objects[self.upload_keys[upload_url]] = data

    async def head_object(self, storage_key: str):
        from app.integrations.storage import ObjectMetadata

        data = self.objects.get(storage_key)
        if data is None:
            return None
        return ObjectMetadata(content_length=len(data), etag='"mock-etag"')

    async def delete_object(self, storage_key: str) -> bool:
        from app.integrations.storage import StorageError

        if storage_key in self.fail_deletes:
            raise StorageError("simulated storage deletion failure")
        self.objects.pop(storage_key, None)
        return True


@pytest_asyncio.fixture
async def tracked_emails():
    emails: set[str] = set()
    yield emails

    if not emails:
        return

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.folder import Folder
    from app.models.link_share import LinkShare
    from app.models.refresh_token import RefreshToken
    from app.models.share import Share
    from app.models.user import User

    async with AsyncSessionFactory() as db:
        async with db.begin():
            user_ids = list(await db.scalars(select(User.id).where(User.email.in_(emails))))
            if user_ids:
                await db.execute(delete(File).where(File.owner_id.in_(user_ids)))
                await db.execute(delete(Folder).where(Folder.owner_id.in_(user_ids)))
                await db.execute(
                    delete(Share).where(
                        (Share.shared_by_id.in_(user_ids)) | (Share.shared_with_id.in_(user_ids))
                    )
                )
                await db.execute(delete(LinkShare).where(LinkShare.created_by_id.in_(user_ids)))
                await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))


@pytest_asyncio.fixture
async def file_client(monkeypatch, tracked_emails):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "test-access-secret-for-phase-three-000")
    monkeypatch.setenv("JWT_REFRESH_SECRET", "test-refresh-secret-for-phase-three-000")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173"]')
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "phase-three-test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "phase-three-test-secret")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:8000/api/v1/auth/google/callback",
    )

    from app.integrations.storage import get_storage_client
    from app.main import app

    storage = FakeStorage()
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


def _new_email() -> str:
    return f"phase3-{uuid4().hex}@example.com"


async def _csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get(f"{AUTH}/csrf")
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


async def _register_user(
    client: httpx.AsyncClient,
    tracked_emails: set[str],
) -> tuple[dict, dict[str, str]]:
    email = _new_email()
    tracked_emails.add(email)
    headers = await _csrf_headers(client)
    response = await client.post(
        f"{AUTH}/register",
        headers=headers,
        json={"email": email, "password": "Correct horse battery staple"},
    )
    assert response.status_code == 201, response.text
    profile = (await client.get(f"{AUTH}/me")).json()
    return profile, await _csrf_headers(client)


@pytest.mark.asyncio
async def test_two_phase_upload_and_quota_usage(file_client, tracked_emails):
    client, storage = file_client
    profile, headers = await _register_user(client, tracked_emails)

    initialized = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={
            "filename": "sample.txt",
            "mime_type": "text/plain",
            "size_bytes": 4,
        },
    )
    assert initialized.status_code == 201, initialized.text
    upload = initialized.json()
    assert upload["file"]["status"] == "pending"
    await storage.simulate_upload(upload["upload_url"], b"data")

    completed = await client.post(
        f"{FILES}/{upload['file']['id']}/complete-upload",
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["file"]["status"] == "active"

    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    async with AsyncSessionFactory() as db:
        stored_file = await db.get(File, UUID(upload["file"]["id"]))
        assert stored_file is not None
        assert stored_file.upload_expires_at is None

    usage = await client.get(f"{AUTH}/me")
    assert usage.status_code == 200
    assert usage.json()["id"] == profile["id"]
    assert usage.json()["used_bytes"] == 4

    too_large = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={
            "filename": "oversized.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 104_857_601,
        },
    )
    assert too_large.status_code == 413
    assert too_large.json()["detail"]["code"] == "file_too_large"


@pytest.mark.asyncio
async def test_quota_reservation_serializes_concurrent_uploads(file_client, tracked_emails):
    client, _ = file_client
    profile, headers = await _register_user(client, tracked_emails)
    user_id = UUID(profile["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.user import User

    async with AsyncSessionFactory() as db:
        async with db.begin():
            user = await db.get(User, user_id)
            assert user is not None
            user.quota_limit_bytes = 150_000_000

    payloads = [
        {
            "filename": f"race-{number}.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 100_000_000,
        }
        for number in range(2)
    ]
    results = await asyncio.gather(
        *(
            client.post(
                f"{FILES}/init-upload",
                headers=headers,
                json=payload,
            )
            for payload in payloads
        )
    )
    statuses = sorted(response.status_code for response in results)
    assert statuses == [201, 413], [response.text for response in results]
    quota_error = next(response for response in results if response.status_code == 413)
    assert quota_error.json()["detail"]["code"] == "quota_exceeded"

    usage = await client.get(f"{AUTH}/me")
    assert usage.json()["used_bytes"] == 100_000_000


@pytest.mark.asyncio
async def test_size_mismatch_deletes_object_and_reservation(file_client, tracked_emails):
    client, storage = file_client
    _, headers = await _register_user(client, tracked_emails)
    initialized = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={
            "filename": "mismatch.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 4,
        },
    )
    upload = initialized.json()
    storage_key = storage.upload_keys[upload["upload_url"]]
    await storage.simulate_upload(upload["upload_url"], b"wrong")

    response = await client.post(
        f"{FILES}/{upload['file']['id']}/complete-upload",
        headers=headers,
    )
    assert response.status_code == 400
    assert storage_key not in storage.objects

    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    async with AsyncSessionFactory() as db:
        assert await db.get(File, UUID(upload["file"]["id"])) is None
    assert (await client.get(f"{AUTH}/me")).json()["used_bytes"] == 0


@pytest.mark.asyncio
async def test_size_mismatch_retains_reservation_if_object_cleanup_fails(
    file_client,
    tracked_emails,
):
    client, storage = file_client
    _, headers = await _register_user(client, tracked_emails)
    initialized = await client.post(
        f"{FILES}/init-upload",
        headers=headers,
        json={
            "filename": "retry-mismatch.bin",
            "mime_type": "application/octet-stream",
            "size_bytes": 4,
        },
    )
    upload = initialized.json()
    file_id = UUID(upload["file"]["id"])
    storage_key = storage.upload_keys[upload["upload_url"]]
    await storage.simulate_upload(upload["upload_url"], b"wrong")
    storage.fail_deletes.add(storage_key)

    failed_cleanup = await client.post(
        f"{FILES}/{file_id}/complete-upload",
        headers=headers,
    )
    assert failed_cleanup.status_code == 502
    assert storage_key in storage.objects

    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    async with AsyncSessionFactory() as db:
        reservation = await db.get(File, file_id)
        assert reservation is not None
        assert reservation.status == "pending"

    storage.fail_deletes.clear()
    retried = await client.post(
        f"{FILES}/{file_id}/complete-upload",
        headers=headers,
    )
    assert retried.status_code == 400
    assert storage_key not in storage.objects


@pytest.mark.asyncio
async def test_preview_urls_are_inline_only_for_allowlisted_mime_types(
    file_client,
    tracked_emails,
):
    client, _ = file_client
    profile, _ = await _register_user(client, tracked_emails)
    user_id = UUID(profile["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    files = [
        File(
            owner_id=user_id,
            name=name,
            mime_type=mime_type,
            size_bytes=1,
            storage_key=f"test/{uuid4()}",
            status="active",
        )
        for name, mime_type in (
            ("photo.png", "image/png"),
            ("document.pdf", "application/pdf"),
            ("archive.zip", "application/zip"),
            ("vector.svg", "image/svg+xml"),
        )
    ]
    async with AsyncSessionFactory() as db:
        db.add_all(files)
        await db.commit()
        file_ids = [file.id for file in files]

    for file_id, expected_previewable, expected_disposition in (
        (file_ids[0], True, "inline"),
        (file_ids[1], True, "inline"),
        (file_ids[2], False, "attachment"),
        (file_ids[3], False, "attachment"),
    ):
        response = await client.get(f"{FILES}/{file_id}/preview")
        assert response.status_code == 200, response.text
        assert response.json()["previewable"] is expected_previewable
        query = parse_qs(urlsplit(response.json()["url"]).query)
        assert query["response-content-disposition"][0].startswith(expected_disposition)

    download = await client.get(f"{FILES}/{file_ids[0]}/download")
    query = parse_qs(urlsplit(download.json()["url"]).query)
    assert query["response-content-disposition"][0].startswith("attachment")


@pytest.mark.asyncio
async def test_expired_upload_reaper_cleans_object_and_releases_quota(
    file_client,
    tracked_emails,
):
    client, storage = file_client
    profile, _ = await _register_user(client, tracked_emails)
    user_id = UUID(profile["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.services.quota_service import get_user_used_bytes
    from app.services.reaper_service import cleanup_expired_uploads

    expired = File(
        owner_id=user_id,
        name="abandoned.bin",
        mime_type="application/octet-stream",
        size_bytes=321,
        storage_key=f"users/{user_id}/{uuid4()}",
        status="pending",
        upload_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    async with AsyncSessionFactory() as db:
        db.add(expired)
        await db.commit()
        file_id = expired.id
        storage_key = expired.storage_key

    storage.objects[storage_key] = b"abandoned"
    async with AsyncSessionFactory() as db:
        assert await get_user_used_bytes(db, user_id) == 0

    assert await cleanup_expired_uploads(AsyncSessionFactory, storage) == 1
    assert storage_key not in storage.objects
    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is None


@pytest.mark.asyncio
async def test_reaper_retains_reservation_when_storage_delete_fails(
    file_client,
    tracked_emails,
):
    client, storage = file_client
    profile, _ = await _register_user(client, tracked_emails)
    user_id = UUID(profile["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.services.reaper_service import cleanup_expired_uploads

    expired = File(
        owner_id=user_id,
        name="storage-error.bin",
        mime_type="application/octet-stream",
        size_bytes=10,
        storage_key=f"users/{user_id}/{uuid4()}",
        status="pending",
        upload_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    async with AsyncSessionFactory() as db:
        db.add(expired)
        await db.commit()
        file_id = expired.id
        storage_key = expired.storage_key

    storage.objects[storage_key] = b"reserved"
    storage.fail_deletes.add(storage_key)
    assert await cleanup_expired_uploads(AsyncSessionFactory, storage) == 0
    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is not None

    storage.fail_deletes.clear()
    assert await cleanup_expired_uploads(AsyncSessionFactory, storage) == 1
