from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

API = "/api/v1"
AUTH = f"{API}/auth"
ORIGIN = "http://localhost:5173"


class FakeStorage:
    def __init__(self) -> None:
        self.upload_keys: dict[str, str] = {}
        self.objects: dict[str, bytes] = {}
        self.deleted_keys: list[str] = []

    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str:
        url = f"https://storage.test/upload/{uuid4()}"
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
        return f"https://storage.test/download/{storage_key}"

    async def simulate_upload(self, upload_url: str, data: bytes) -> None:
        self.objects[self.upload_keys[upload_url]] = data

    async def head_object(self, storage_key: str):
        from app.integrations.storage import ObjectMetadata

        data = self.objects.get(storage_key)
        if data is None:
            return None
        return ObjectMetadata(content_length=len(data), etag='"mock-etag"')

    async def delete_object(self, storage_key: str) -> bool:
        self.deleted_keys.append(storage_key)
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
                await db.execute(delete(Share).where(Share.shared_by_id.in_(user_ids)))
                await db.execute(delete(Share).where(Share.shared_with_id.in_(user_ids)))
                await db.execute(delete(LinkShare).where(LinkShare.created_by_id.in_(user_ids)))
                await db.execute(delete(Folder).where(Folder.owner_id.in_(user_ids)))
                await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))


@pytest_asyncio.fixture
async def lifecycle_clients(monkeypatch, tracked_emails):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "test-access-secret-for-phase-six-000000")
    monkeypatch.setenv("JWT_REFRESH_SECRET", "test-refresh-secret-for-phase-six-000000")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173"]')

    from app.integrations.storage import get_storage_client
    from app.main import app

    storage = FakeStorage()
    app.dependency_overrides[get_storage_client] = lambda: storage
    transport = httpx.ASGITransport(app=app)
    clients: list[httpx.AsyncClient] = []

    async def create_client() -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        clients.append(client)
        return client

    try:
        yield create_client, storage
    finally:
        for client in clients:
            await client.aclose()
        app.dependency_overrides.pop(get_storage_client, None)


async def _csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get(f"{AUTH}/csrf")
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


async def _register(client: httpx.AsyncClient, tracked_emails: set[str]) -> str:
    email = f"phase6-{uuid4().hex}@example.com"
    tracked_emails.add(email)
    response = await client.post(
        f"{AUTH}/register",
        headers=await _csrf_headers(client),
        json={"email": email, "password": "Correct horse battery staple"},
    )
    assert response.status_code == 201, response.text
    return email


async def _upload(
    client: httpx.AsyncClient,
    storage: FakeStorage,
    folder_id: str,
    filename: str,
    mime_type: str,
    contents: bytes,
) -> str:
    initialized = await client.post(
        f"{API}/files/init-upload",
        headers=await _csrf_headers(client),
        json={
            "filename": filename,
            "mime_type": mime_type,
            "size_bytes": len(contents),
            "folder_id": folder_id,
        },
    )
    assert initialized.status_code == 201, initialized.text
    upload = initialized.json()
    await storage.simulate_upload(upload["upload_url"], contents)
    completed = await client.post(
        f"{API}/files/{upload['file']['id']}/complete-upload",
        headers=await _csrf_headers(client),
    )
    assert completed.status_code == 200, completed.text
    return upload["file"]["id"]


@pytest.mark.asyncio
async def test_full_user_lifecycle_through_trash_and_quota_release(
    lifecycle_clients,
    tracked_emails,
):
    create_client, storage = lifecycle_clients
    owner_client = await create_client()
    teammate_client = await create_client()
    visitor_client = await create_client()
    owner_email = await _register(owner_client, tracked_emails)
    teammate_email = await _register(teammate_client, tracked_emails)

    root = await owner_client.post(
        f"{API}/folders",
        headers=await _csrf_headers(owner_client),
        json={"name": "Lifecycle archive"},
    )
    assert root.status_code == 201, root.text
    root_id = root.json()["id"]
    nested = await owner_client.post(
        f"{API}/folders",
        headers=await _csrf_headers(owner_client),
        json={"name": "Nested", "parent_id": root_id},
    )
    assert nested.status_code == 201, nested.text
    nested_id = nested.json()["id"]

    owner_file_id = await _upload(
        owner_client,
        storage,
        nested_id,
        "owner.png",
        "image/png",
        b"PNG!",
    )
    download = await owner_client.get(f"{API}/files/{owner_file_id}/download")
    preview = await owner_client.get(f"{API}/files/{owner_file_id}/preview")
    assert download.status_code == 200
    assert preview.status_code == 200
    assert preview.json()["previewable"] is True

    share = await owner_client.post(
        f"{API}/shares",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": root_id,
            "target_email": teammate_email,
            "role": "editor",
        },
    )
    assert share.status_code == 201, share.text
    teammate_file_id = await _upload(
        teammate_client,
        storage,
        nested_id,
        "teammate.txt",
        "text/plain",
        b"hello",
    )
    owner_profile = (await owner_client.get(f"{AUTH}/me")).json()
    teammate_profile = (await teammate_client.get(f"{AUTH}/me")).json()
    assert owner_profile["used_bytes"] == 9
    assert teammate_profile["used_bytes"] == 0

    link = await owner_client.post(
        f"{API}/public-links",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": root_id,
            "password": "lifecycle link secret",
        },
    )
    assert link.status_code == 201, link.text
    public_path = httpx.URL(link.json()["public_url"]).path
    locked = await visitor_client.get(public_path)
    assert locked.status_code == 200
    assert locked.json()["requires_password"] is True
    verified = await visitor_client.post(
        f"{public_path}/verify-password",
        headers=await _csrf_headers(visitor_client),
        json={"password": "lifecycle link secret"},
    )
    assert verified.status_code == 200
    public_folder = await visitor_client.get(f"{public_path}/folders/{nested_id}")
    assert public_folder.status_code == 200, public_folder.text
    assert {item["id"] for item in public_folder.json()["files"]} == {
        owner_file_id,
        teammate_file_id,
    }

    trashed_file = await owner_client.delete(
        f"{API}/files/{owner_file_id}",
        headers=await _csrf_headers(owner_client),
    )
    assert trashed_file.status_code == 204
    trashed_folder = await owner_client.delete(
        f"{API}/folders/{root_id}",
        headers=await _csrf_headers(owner_client),
    )
    assert trashed_folder.status_code == 204
    trash = (await owner_client.get(f"{API}/trash")).json()
    assert {item["id"] for item in trash["files"]} == {owner_file_id}
    assert {item["id"] for item in trash["folders"]} == {root_id}

    restored_folder = await owner_client.post(
        f"{API}/trash/folders/{root_id}/restore",
        headers=await _csrf_headers(owner_client),
    )
    assert restored_folder.status_code == 200, restored_folder.text
    assert (await owner_client.get(f"{API}/files/{teammate_file_id}")).status_code == 200
    assert (await owner_client.get(f"{API}/files/{owner_file_id}")).status_code == 404
    restored_file = await owner_client.post(
        f"{API}/trash/files/{owner_file_id}/restore",
        headers=await _csrf_headers(owner_client),
    )
    assert restored_file.status_code == 200, restored_file.text
    assert restored_file.json()["folder_id"] == nested_id

    trashed_again = await owner_client.delete(
        f"{API}/folders/{root_id}",
        headers=await _csrf_headers(owner_client),
    )
    assert trashed_again.status_code == 204
    emptied = await owner_client.delete(
        f"{API}/trash",
        headers=await _csrf_headers(owner_client),
    )
    assert emptied.status_code == 200, emptied.text
    assert emptied.json()["deleted_files"] == 2
    assert emptied.json()["deleted_folders"] == 2
    final_profile = (await owner_client.get(f"{AUTH}/me")).json()
    assert final_profile["used_bytes"] == 0
    assert storage.objects == {}
    assert set(storage.deleted_keys) == set(storage.upload_keys.values())
    assert owner_email in tracked_emails


@pytest.mark.asyncio
async def test_rate_limits_security_headers_and_sanitized_errors(
    lifecycle_clients,
    tracked_emails,
):
    create_client, _ = lifecycle_clients
    owner_client = await create_client()
    owner_email = await _register(owner_client, tracked_emails)

    from app.core.config import get_settings
    from app.core.rate_limit import limiter
    from app.db.session import get_db
    from app.main import app

    settings = get_settings()
    original_login_limit = settings.rate_limit_login
    original_register_limit = settings.rate_limit_register
    original_refresh_limit = settings.rate_limit_refresh
    original_public_limit = settings.rate_limit_public_password
    original_environment = settings.environment
    settings.rate_limit_register = "2/minute"
    settings.rate_limit_login = "2/minute"
    settings.rate_limit_refresh = "2/minute"
    settings.rate_limit_public_password = "2/minute"
    limiter.reset()
    limiter.enabled = True
    try:
        profile = await owner_client.get(f"{AUTH}/me")
        assert profile.status_code == 200
        assert profile.headers["cache-control"] == "no-store"
        assert profile.headers["x-content-type-options"] == "nosniff"
        assert profile.headers["x-frame-options"] == "DENY"
        assert profile.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert profile.headers["permissions-policy"] == ("camera=(), microphone=(), geolocation=()")
        preflight = await owner_client.options(
            f"{AUTH}/login",
            headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"},
        )
        assert preflight.status_code == 200
        assert preflight.headers["x-content-type-options"] == "nosniff"
        assert preflight.headers["cache-control"] == "no-store"

        visitor = await create_client()
        for attempt in range(3):
            email = f"phase6-throttled-{uuid4().hex}@example.com"
            tracked_emails.add(email)
            registration = await visitor.post(
                f"{AUTH}/register",
                headers=await _csrf_headers(visitor),
                json={"email": email, "password": "Correct horse battery staple"},
            )
            if attempt < 2:
                assert registration.status_code == 201, registration.text
            else:
                assert registration.status_code == 429, registration.text
                assert int(registration.headers["retry-after"]) > 0

        for attempt in range(3):
            login = await owner_client.post(
                f"{AUTH}/login",
                headers=await _csrf_headers(owner_client),
                json={"email": owner_email, "password": "not the password"},
            )
            if attempt < 2:
                assert login.status_code == 401, login.text
            else:
                assert login.status_code == 429, login.text
                assert int(login.headers["retry-after"]) > 0

        refresh_client = await create_client()
        for attempt in range(3):
            refresh = await refresh_client.post(
                f"{AUTH}/refresh",
                headers=await _csrf_headers(refresh_client),
            )
            if attempt < 2:
                assert refresh.status_code == 401, refresh.text
            else:
                assert refresh.status_code == 429, refresh.text
                assert int(refresh.headers["retry-after"]) > 0

        folder = await owner_client.post(
            f"{API}/folders",
            headers=await _csrf_headers(owner_client),
            json={"name": "Rate limit folder"},
        )
        assert folder.status_code == 201, folder.text
        link = await owner_client.post(
            f"{API}/public-links",
            headers=await _csrf_headers(owner_client),
            json={
                "resource_type": "folder",
                "resource_id": folder.json()["id"],
                "password": "rate limit secret",
            },
        )
        assert link.status_code == 201, link.text
        public_path = httpx.URL(link.json()["public_url"]).path
        for attempt in range(3):
            verification = await visitor.post(
                f"{public_path}/verify-password",
                headers=await _csrf_headers(visitor),
                json={"password": "incorrect"},
            )
            if attempt < 2:
                assert verification.status_code == 401, verification.text
            else:
                assert verification.status_code == 429, verification.text
                assert int(verification.headers["retry-after"]) > 0

        settings.environment = "production"

        async def failing_database():
            raise RuntimeError("sensitive SQL details")

        app.dependency_overrides[get_db] = failing_database
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as error_client:
            error_response = await error_client.get(f"{API}/health")
        assert error_response.status_code == 500
        assert error_response.json() == {"detail": "Internal server error"}
        assert "sensitive SQL details" not in error_response.text
        assert error_response.headers["x-content-type-options"] == "nosniff"
    finally:
        app.dependency_overrides.pop(get_db, None)
        settings.rate_limit_register = original_register_limit
        settings.rate_limit_login = original_login_limit
        settings.rate_limit_refresh = original_refresh_limit
        settings.rate_limit_public_password = original_public_limit
        settings.environment = original_environment
        limiter.enabled = False
        limiter.reset()


@pytest.mark.asyncio
async def test_forwarded_client_ip_requires_a_trusted_immediate_proxy(lifecycle_clients):
    from starlette.requests import Request

    from app.core.config import get_settings
    from app.core.rate_limit import client_ip_key

    settings = get_settings()
    original_trusted_proxies = settings.rate_limit_trusted_proxies

    def make_request(peer: str, forwarded_for: str) -> Request:
        return Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/",
                "raw_path": b"/",
                "query_string": b"",
                "headers": [(b"x-forwarded-for", forwarded_for.encode())],
                "client": (peer, 443),
                "server": ("testserver", 443),
            }
        )

    try:
        settings.rate_limit_trusted_proxies = []
        untrusted_header = make_request("198.51.100.10", "203.0.113.25")
        assert client_ip_key(untrusted_header) == "198.51.100.10"

        settings.rate_limit_trusted_proxies = ["10.0.0.0/8"]
        trusted_proxy = make_request("10.0.0.2", "203.0.113.25, 10.1.1.2")
        assert client_ip_key(trusted_proxy) == "203.0.113.25"
    finally:
        settings.rate_limit_trusted_proxies = original_trusted_proxies
