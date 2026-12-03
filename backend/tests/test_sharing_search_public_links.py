from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

API = "/api/v1"
AUTH = f"{API}/auth"
ORIGIN = "http://localhost:5173"


class FakeStorage:
    def generate_presigned_put(
        self,
        storage_key: str,
        content_type: str,
        size_bytes: int,
        expires_in: int = 900,
    ) -> str:
        return f"https://storage.test/{storage_key}"

    def generate_presigned_get(
        self,
        storage_key: str,
        filename: str,
        mime_type: str,
        inline: bool = False,
        expires_in: int = 300,
    ) -> str:
        return f"https://storage.test/{storage_key}"

    async def head_object(self, storage_key: str):
        return None

    async def delete_object(self, storage_key: str) -> bool:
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
async def phase5_clients(monkeypatch, tracked_emails):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "test-access-secret-for-phase-five-000000")
    monkeypatch.setenv("JWT_REFRESH_SECRET", "test-refresh-secret-for-phase-five-000000")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173"]')

    from app.integrations.storage import get_storage_client
    from app.main import app

    app.dependency_overrides[get_storage_client] = lambda: FakeStorage()
    transport = httpx.ASGITransport(app=app)
    clients: list[httpx.AsyncClient] = []

    async def create_client() -> httpx.AsyncClient:
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        clients.append(client)
        return client

    try:
        yield create_client
    finally:
        for client in clients:
            await client.aclose()
        app.dependency_overrides.pop(get_storage_client, None)


async def _csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get(f"{AUTH}/csrf")
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


async def _register(client: httpx.AsyncClient, tracked_emails: set[str]) -> str:
    email = f"phase5-{uuid4().hex}@example.com"
    tracked_emails.add(email)
    response = await client.post(
        f"{AUTH}/register",
        headers=await _csrf_headers(client),
        json={"email": email, "password": "Correct horse battery staple"},
    )
    assert response.status_code == 201, response.text
    return email


@pytest.mark.asyncio
async def test_sharing_search_and_password_protected_folder_link(
    phase5_clients,
    tracked_emails,
):
    owner_client = await phase5_clients()
    editor_client = await phase5_clients()
    visitor_client = await phase5_clients()
    owner_email = await _register(owner_client, tracked_emails)
    editor_email = await _register(editor_client, tracked_emails)

    root_response = await owner_client.post(
        f"{API}/folders",
        headers=await _csrf_headers(owner_client),
        json={"name": "Shared archive"},
    )
    assert root_response.status_code == 201, root_response.text
    root_id = root_response.json()["id"]
    nested_response = await owner_client.post(
        f"{API}/folders",
        headers=await _csrf_headers(owner_client),
        json={"name": "Nested", "parent_id": root_id},
    )
    assert nested_response.status_code == 201, nested_response.text
    nested_id = nested_response.json()["id"]
    outside_response = await owner_client.post(
        f"{API}/folders",
        headers=await _csrf_headers(owner_client),
        json={"name": "Outside"},
    )
    assert outside_response.status_code == 201, outside_response.text
    outside_id = outside_response.json()["id"]

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.user import User
    from app.services.quota_service import get_user_used_bytes

    nested_file_id = uuid4()
    outside_file_id = uuid4()
    async with AsyncSessionFactory() as db:
        async with db.begin():
            owner = await db.scalar(select(User).where(User.email == owner_email))
            editor = await db.scalar(select(User).where(User.email == editor_email))
            assert owner is not None and editor is not None
            editor.quota_limit_bytes = 1
            db.add_all(
                [
                    File(
                        id=nested_file_id,
                        owner_id=owner.id,
                        folder_id=nested_id,
                        name="100% report.pdf",
                        mime_type="application/pdf",
                        size_bytes=12,
                        storage_key=f"test/{uuid4()}",
                        status="active",
                        is_starred=True,
                    ),
                    File(
                        id=outside_file_id,
                        owner_id=owner.id,
                        folder_id=outside_id,
                        name="outside.pdf",
                        mime_type="application/pdf",
                        size_bytes=15,
                        storage_key=f"test/{uuid4()}",
                        status="active",
                        is_starred=False,
                    ),
                ]
            )

    inherited_viewer = await owner_client.post(
        f"{API}/shares",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": root_id,
            "target_email": editor_email,
            "role": "viewer",
        },
    )
    assert inherited_viewer.status_code == 201, inherited_viewer.text
    denied_write = await editor_client.patch(
        f"{API}/files/{nested_file_id}",
        headers=await _csrf_headers(editor_client),
        json={"name": "blocked.pdf"},
    )
    assert denied_write.status_code == 403

    elevated_editor = await owner_client.post(
        f"{API}/shares",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "file",
            "resource_id": str(nested_file_id),
            "target_email": editor_email,
            "role": "editor",
        },
    )
    assert elevated_editor.status_code == 201, elevated_editor.text
    shared_with_me = await editor_client.get(f"{API}/shares/shared-with-me")
    assert shared_with_me.status_code == 200
    assert {item["resource_id"] for item in shared_with_me.json()["items"]} >= {
        root_id,
        str(nested_file_id),
    }
    direct_shares = await owner_client.get(
        f"{API}/shares",
        params={"resource_type": "file", "resource_id": str(nested_file_id)},
    )
    assert direct_shares.status_code == 200
    assert [item["id"] for item in direct_shares.json()["items"]] == [elevated_editor.json()["id"]]
    allowed_write = await editor_client.patch(
        f"{API}/files/{nested_file_id}",
        headers=await _csrf_headers(editor_client),
        json={"name": "100% editable.pdf"},
    )
    assert allowed_write.status_code == 200, allowed_write.text

    editor_folder_share = await owner_client.post(
        f"{API}/shares",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": nested_id,
            "target_email": editor_email,
            "role": "editor",
        },
    )
    assert editor_folder_share.status_code == 201, editor_folder_share.text
    upload = await editor_client.post(
        f"{API}/files/init-upload",
        headers=await _csrf_headers(editor_client),
        json={
            "filename": "shared-upload.txt",
            "mime_type": "text/plain",
            "size_bytes": 5,
            "folder_id": nested_id,
        },
    )
    assert upload.status_code == 201, upload.text
    upload_file_id = UUID(upload.json()["file"]["id"])
    async with AsyncSessionFactory() as db:
        stored_upload = await db.get(File, upload_file_id)
        owner = await db.scalar(select(User).where(User.email == owner_email))
        editor = await db.scalar(select(User).where(User.email == editor_email))
        assert stored_upload is not None and owner is not None and editor is not None
        assert stored_upload.owner_id == owner.id
        assert await get_user_used_bytes(db, owner.id) == 32
        assert await get_user_used_bytes(db, editor.id) == 0

    escaped_search = await editor_client.get(f"{API}/search", params={"q": "%"})
    assert escaped_search.status_code == 200, escaped_search.text
    assert [item["name"] for item in escaped_search.json()["items"]] == ["100% editable.pdf"]
    outside_search = await editor_client.get(
        f"{API}/search",
        params={"q": "outside"},
    )
    assert outside_search.status_code == 200
    assert outside_search.json()["items"] == []
    pdf_search = await editor_client.get(
        f"{API}/search",
        params={"category": "pdf", "starred": "true"},
    )
    assert pdf_search.status_code == 200, pdf_search.text
    assert [item["id"] for item in pdf_search.json()["items"]] == [str(nested_file_id)]
    assert pdf_search.json()["total"] == 1

    link_response = await owner_client.post(
        f"{API}/public-links",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": root_id,
            "password": "public link password",
        },
    )
    assert link_response.status_code == 201, link_response.text
    public_path = httpx.URL(link_response.json()["public_url"]).path
    link_id = link_response.json()["id"]

    locked = await visitor_client.get(public_path)
    assert locked.status_code == 200
    assert locked.json()["requires_password"] is True
    assert locked.json()["files"] == []

    denied_nested = await visitor_client.get(f"{public_path}/folders/{nested_id}")
    assert denied_nested.status_code == 401
    wrong_password = await visitor_client.post(
        f"{public_path}/verify-password",
        headers=await _csrf_headers(visitor_client),
        json={"password": "incorrect password"},
    )
    assert wrong_password.status_code == 401
    verified = await visitor_client.post(
        f"{public_path}/verify-password",
        headers=await _csrf_headers(visitor_client),
        json={"password": "public link password"},
    )
    assert verified.status_code == 200
    cookie_header = verified.headers.get("set-cookie", "")
    assert "public_link_token=" in cookie_header
    assert "httponly" in cookie_header.lower()
    assert f"Path={public_path}" in cookie_header

    public_root = await visitor_client.get(public_path)
    assert public_root.status_code == 200, public_root.text
    assert [item["id"] for item in public_root.json()["folders"]] == [nested_id]
    public_nested = await visitor_client.get(f"{public_path}/folders/{nested_id}")
    assert public_nested.status_code == 200, public_nested.text
    assert [item["id"] for item in public_nested.json()["breadcrumbs"]] == [root_id, nested_id]
    outside_folder = await visitor_client.get(f"{public_path}/folders/{outside_id}")
    assert outside_folder.status_code == 404
    nested_download = await visitor_client.get(f"{public_path}/files/{nested_file_id}/download")
    assert nested_download.status_code == 200, nested_download.text
    nested_preview = await visitor_client.get(f"{public_path}/files/{nested_file_id}/preview")
    assert nested_preview.status_code == 200
    assert nested_preview.json()["previewable"] is True
    outside_download = await visitor_client.get(f"{public_path}/files/{outside_file_id}/download")
    assert outside_download.status_code == 404

    public_file_link = await owner_client.post(
        f"{API}/public-links",
        headers=await _csrf_headers(owner_client),
        json={"resource_type": "file", "resource_id": str(nested_file_id)},
    )
    assert public_file_link.status_code == 201, public_file_link.text
    public_file_path = httpx.URL(public_file_link.json()["public_url"]).path
    public_file = await visitor_client.get(public_file_path)
    assert public_file.status_code == 200, public_file.text
    assert public_file.json()["file"]["id"] == str(nested_file_id)
    public_file_download = await visitor_client.get(
        f"{public_file_path}/files/{nested_file_id}/download"
    )
    assert public_file_download.status_code == 200

    revoke = await owner_client.delete(
        f"{API}/public-links/{link_id}",
        headers=await _csrf_headers(owner_client),
    )
    assert revoke.status_code == 204
    revoked_visit = await visitor_client.get(public_path)
    assert revoked_visit.status_code == 404

    expiring_link = await owner_client.post(
        f"{API}/public-links",
        headers=await _csrf_headers(owner_client),
        json={
            "resource_type": "folder",
            "resource_id": root_id,
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert expiring_link.status_code == 201, expiring_link.text
    expired_path = httpx.URL(expiring_link.json()["public_url"]).path
    from app.models.link_share import LinkShare

    async with AsyncSessionFactory() as db:
        link = await db.get(LinkShare, UUID(expiring_link.json()["id"]))
        assert link is not None
        link.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()
    expired_visit = await visitor_client.get(expired_path)
    assert expired_visit.status_code == 404
