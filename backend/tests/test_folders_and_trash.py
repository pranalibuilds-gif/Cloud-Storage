from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

API = "/api/v1"
AUTH = f"{API}/auth"
FOLDERS = f"{API}/folders"
FILES = f"{API}/files"
TRASH = f"{API}/trash"
ORIGIN = "http://localhost:5173"


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_deletes: set[str] = set()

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
        from app.integrations.storage import ObjectMetadata

        data = self.objects.get(storage_key)
        if data is None:
            return None
        return ObjectMetadata(len(data), '"mock-etag"')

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
async def drive_client(monkeypatch, tracked_emails):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "test-access-secret-for-phase-four-000000")
    monkeypatch.setenv("JWT_REFRESH_SECRET", "test-refresh-secret-for-phase-four-000000")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173"]')
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "phase-four-test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "phase-four-test-secret")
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


def _email() -> str:
    return f"phase4-{uuid4().hex}@example.com"


async def _csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get(f"{AUTH}/csrf")
    assert response.status_code == 200
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}


async def _register(client: httpx.AsyncClient, tracked_emails: set[str]) -> dict:
    email = _email()
    tracked_emails.add(email)
    response = await client.post(
        f"{AUTH}/register",
        headers=await _csrf_headers(client),
        json={"email": email, "password": "Correct horse battery staple"},
    )
    assert response.status_code == 201, response.text
    return (await client.get(f"{AUTH}/me")).json()


async def _create_folder(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    name: str,
    parent_id: str | None = None,
) -> dict:
    response = await client.post(
        FOLDERS,
        headers=headers,
        json={"name": name, "parent_id": parent_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _file(
    owner_id: UUID,
    name: str,
    *,
    folder_id: UUID | None = None,
    size_bytes: int = 1,
    deleted_at: datetime | None = None,
    trashed_by_cascade: bool = False,
):
    from app.models.file import File

    return File(
        owner_id=owner_id,
        folder_id=folder_id,
        name=name,
        mime_type="application/octet-stream",
        size_bytes=size_bytes,
        storage_key=f"users/{owner_id}/{uuid4()}",
        status="active",
        deleted_at=deleted_at,
        trashed_by_cascade=trashed_by_cascade,
    )


@pytest.mark.asyncio
async def test_nested_listing_sorting_breadcrumbs_and_cycle_rejection(
    drive_client,
    tracked_emails,
):
    client, _ = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    await _create_folder(client, headers, "Zeta")
    root_a = await _create_folder(client, headers, "Alpha")
    child = await _create_folder(client, headers, "Child", root_a["id"])
    grandchild = await _create_folder(client, headers, "Grandchild", child["id"])

    from app.db.session import AsyncSessionFactory

    async with AsyncSessionFactory() as db:
        db.add_all(
            [
                _file(user_id, "z-file.txt"),
                _file(user_id, "a-file.txt", folder_id=UUID(child["id"])),
            ]
        )
        await db.commit()

    root_listing = await client.get(f"{FOLDERS}?sort_by=name&sort_order=asc")
    assert root_listing.status_code == 200
    assert [folder["name"] for folder in root_listing.json()["folders"]] == ["Alpha", "Zeta"]
    assert [file["name"] for file in root_listing.json()["files"]] == ["z-file.txt"]

    child_listing = await client.get(f"{FOLDERS}/{child['id']}?sort_by=name&sort_order=desc")
    assert child_listing.status_code == 200
    assert [folder["name"] for folder in child_listing.json()["breadcrumbs"]] == [
        "Alpha",
        "Child",
    ]
    assert [folder["name"] for folder in child_listing.json()["folders"]] == ["Grandchild"]
    assert [file["name"] for file in child_listing.json()["files"]] == ["a-file.txt"]

    renamed = await client.patch(
        f"{FOLDERS}/{root_a['id']}",
        headers=headers,
        json={"name": "Renamed", "is_starred": True},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Renamed"
    assert renamed.json()["is_starred"] is True

    into_self = await client.patch(
        f"{FOLDERS}/{root_a['id']}",
        headers=headers,
        json={"parent_id": root_a["id"]},
    )
    assert into_self.status_code == 422
    into_descendant = await client.patch(
        f"{FOLDERS}/{root_a['id']}",
        headers=headers,
        json={"parent_id": grandchild["id"]},
    )
    assert into_descendant.status_code == 422


@pytest.mark.asyncio
async def test_folder_trash_restore_preserves_individually_trashed_descendants(
    drive_client,
    tracked_emails,
):
    client, _ = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    root = await _create_folder(client, headers, "Parent")
    child = await _create_folder(client, headers, "Child", root["id"])
    grandchild = await _create_folder(client, headers, "Grandchild", child["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.folder import Folder

    cascaded_file = _file(
        user_id,
        "cascaded.bin",
        folder_id=UUID(grandchild["id"]),
        size_bytes=20,
    )
    individually_trashed = _file(
        user_id,
        "already-trashed.bin",
        folder_id=UUID(child["id"]),
        size_bytes=30,
        trashed_by_cascade=False,
    )
    async with AsyncSessionFactory() as db:
        db.add_all([cascaded_file, individually_trashed])
        await db.commit()
        cascaded_file_id = cascaded_file.id
        individually_trashed_id = individually_trashed.id

    individual_delete = await client.delete(
        f"{FILES}/{individually_trashed_id}",
        headers=await _csrf_headers(client),
    )
    assert individual_delete.status_code == 204
    delete_folder = await client.delete(
        f"{FOLDERS}/{root['id']}",
        headers=await _csrf_headers(client),
    )
    assert delete_folder.status_code == 204
    async with AsyncSessionFactory() as db:
        stored_root = await db.get(Folder, UUID(root["id"]))
        stored_child = await db.get(Folder, UUID(child["id"]))
        stored_grandchild = await db.get(Folder, UUID(grandchild["id"]))
        stored_cascaded = await db.get(File, cascaded_file_id)
        stored_individual = await db.get(File, individually_trashed_id)
        assert stored_root is not None and stored_root.trashed_by_cascade is False
        assert stored_child is not None and stored_child.trashed_by_cascade is True
        assert stored_grandchild is not None and stored_grandchild.trashed_by_cascade is True
        assert stored_cascaded is not None and stored_cascaded.trashed_by_cascade is True
        assert stored_individual is not None and stored_individual.trashed_by_cascade is False

    trash = await client.get(TRASH)
    assert {folder["id"] for folder in trash.json()["folders"]} == {root["id"]}
    assert {file["id"] for file in trash.json()["files"]} == {str(individually_trashed_id)}
    assert (await client.get(f"{AUTH}/me")).json()["used_bytes"] == 50

    restore = await client.post(
        f"{TRASH}/folders/{root['id']}/restore",
        headers=await _csrf_headers(client),
    )
    assert restore.status_code == 200, restore.text
    async with AsyncSessionFactory() as db:
        stored_root = await db.get(Folder, UUID(root["id"]))
        stored_child = await db.get(Folder, UUID(child["id"]))
        stored_grandchild = await db.get(Folder, UUID(grandchild["id"]))
        stored_cascaded = await db.get(File, cascaded_file_id)
        stored_individual = await db.get(File, individually_trashed_id)
        assert stored_root is not None and stored_root.deleted_at is None
        assert stored_child is not None and stored_child.deleted_at is None
        assert stored_grandchild is not None and stored_grandchild.deleted_at is None
        assert stored_cascaded is not None and stored_cascaded.deleted_at is None
        assert stored_individual is not None and stored_individual.deleted_at is not None
        assert stored_individual.trashed_by_cascade is False


@pytest.mark.asyncio
async def test_file_move_and_restore_to_root_when_parent_is_trashed(
    drive_client,
    tracked_emails,
):
    client, _ = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    parent = await _create_folder(client, headers, "Parent")
    target = await _create_folder(client, headers, "Target")

    from app.db.session import AsyncSessionFactory
    from app.models.folder import Folder
    from app.models.user import User

    file = _file(user_id, "move-me.bin", folder_id=UUID(parent["id"]))
    async with AsyncSessionFactory() as db:
        db.add(file)
        other_email = _email()
        tracked_emails.add(other_email)
        other_id = uuid4()
        foreign_folder_id = uuid4()
        db.add(User(id=other_id, email=other_email))
        await db.flush()
        db.add(
            Folder(
                id=foreign_folder_id,
                owner_id=other_id,
                name="Foreign folder",
            )
        )
        await db.commit()
        file_id = file.id

    move = await client.patch(
        f"{FILES}/{file_id}",
        headers=headers,
        json={"folder_id": target["id"]},
    )
    assert move.status_code == 200, move.text
    assert move.json()["folder_id"] == target["id"]

    cross_owner_file_move = await client.patch(
        f"{FILES}/{file_id}",
        headers=headers,
        json={"folder_id": str(foreign_folder_id)},
    )
    assert cross_owner_file_move.status_code == 403
    cross_owner_folder_move = await client.patch(
        f"{FOLDERS}/{parent['id']}",
        headers=headers,
        json={"parent_id": str(foreign_folder_id)},
    )
    assert cross_owner_folder_move.status_code == 403

    move_to_root = await client.patch(
        f"{FILES}/{file_id}",
        headers=headers,
        json={"folder_id": None},
    )
    assert move_to_root.status_code == 200
    assert move_to_root.json()["folder_id"] is None

    trashed_file = _file(user_id, "restore-me.bin", folder_id=UUID(parent["id"]))
    async with AsyncSessionFactory() as db:
        db.add(trashed_file)
        await db.commit()
        trashed_file_id = trashed_file.id

    assert (await client.delete(f"{FOLDERS}/{parent['id']}", headers=headers)).status_code == 204
    restored = await client.post(f"{TRASH}/files/{trashed_file_id}/restore", headers=headers)
    assert restored.status_code == 200, restored.text
    assert restored.json()["folder_id"] is None
    assert restored.json()["status"] == "active"


@pytest.mark.asyncio
async def test_permanent_file_delete_is_storage_first_and_cleans_shares(
    drive_client,
    tracked_emails,
):
    client, storage = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.link_share import LinkShare
    from app.models.share import Share

    file = _file(
        user_id,
        "forever.bin",
        deleted_at=datetime.now(UTC),
        trashed_by_cascade=False,
    )
    async with AsyncSessionFactory() as db:
        db.add(file)
        await db.flush()
        db.add_all(
            [
                Share(
                    resource_type="file",
                    resource_id=file.id,
                    shared_by_id=user_id,
                    shared_with_id=user_id,
                    role="viewer",
                ),
                LinkShare(
                    token_hash=f"hash-{uuid4().hex}",
                    resource_type="file",
                    resource_id=file.id,
                    created_by_id=user_id,
                ),
            ]
        )
        await db.commit()
        file_id = file.id
        storage_key = file.storage_key

    storage.objects[storage_key] = b"binary"
    storage.fail_deletes.add(storage_key)
    failed_delete = await client.delete(
        f"{TRASH}/files/{file_id}", headers=await _csrf_headers(client)
    )
    assert failed_delete.status_code == 502

    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is not None
        assert await db.scalar(
            select(Share.id).where(Share.resource_type == "file", Share.resource_id == file_id)
        )
        assert await db.scalar(
            select(LinkShare.id).where(
                LinkShare.resource_type == "file",
                LinkShare.resource_id == file_id,
            )
        )
    assert storage_key in storage.objects

    storage.fail_deletes.clear()
    deleted = await client.delete(f"{TRASH}/files/{file_id}", headers=await _csrf_headers(client))
    assert deleted.status_code == 204
    assert storage_key not in storage.objects
    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is None
        assert await db.scalar(select(Share.id).where(Share.resource_id == file_id)) is None
        assert await db.scalar(select(LinkShare.id).where(LinkShare.resource_id == file_id)) is None


@pytest.mark.asyncio
async def test_empty_trash_purges_folder_subtree_and_releases_quota(
    drive_client,
    tracked_emails,
):
    client, storage = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    root = await _create_folder(client, headers, "Trash root")
    child = await _create_folder(client, headers, "Trash child", root["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.folder import Folder
    from app.models.link_share import LinkShare
    from app.models.share import Share

    nested_file = _file(user_id, "nested.bin", folder_id=UUID(child["id"]), size_bytes=12)
    root_file = _file(user_id, "root.bin", size_bytes=13, deleted_at=datetime.now(UTC))
    async with AsyncSessionFactory() as db:
        db.add_all([nested_file, root_file])
        await db.flush()
        db.add_all(
            [
                Share(
                    resource_type="folder",
                    resource_id=UUID(root["id"]),
                    shared_by_id=user_id,
                    shared_with_id=user_id,
                    role="viewer",
                ),
                LinkShare(
                    token_hash=f"hash-{uuid4().hex}",
                    resource_type="folder",
                    resource_id=UUID(child["id"]),
                    created_by_id=user_id,
                ),
            ]
        )
        await db.commit()
        nested_file_id = nested_file.id
        root_file_id = root_file.id
        nested_key = nested_file.storage_key
        root_key = root_file.storage_key

    storage.objects[nested_key] = b"nested"
    storage.objects[root_key] = b"root"
    assert (await client.delete(f"{FOLDERS}/{root['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"{AUTH}/me")).json()["used_bytes"] == 25

    storage.fail_deletes.add(root_key)
    failed_empty = await client.delete(TRASH, headers=await _csrf_headers(client))
    assert failed_empty.status_code == 502
    async with AsyncSessionFactory() as db:
        assert await db.get(File, nested_file_id) is not None
        assert await db.get(File, root_file_id) is not None
        assert await db.get(Folder, UUID(root["id"])) is not None
        assert await db.scalar(select(Share.id).where(Share.resource_id == UUID(root["id"])))
        assert await db.scalar(
            select(LinkShare.id).where(LinkShare.resource_id == UUID(child["id"]))
        )
    assert (await client.get(f"{AUTH}/me")).json()["used_bytes"] == 25

    storage.fail_deletes.clear()
    emptied = await client.delete(TRASH, headers=await _csrf_headers(client))
    assert emptied.status_code == 200, emptied.text
    assert emptied.json() == {"deleted_files": 2, "deleted_folders": 2}
    assert nested_key not in storage.objects
    assert root_key not in storage.objects
    assert (await client.get(f"{AUTH}/me")).json()["used_bytes"] == 0

    async with AsyncSessionFactory() as db:
        assert await db.get(File, nested_file_id) is None
        assert await db.get(File, root_file_id) is None
        assert await db.get(Folder, UUID(root["id"])) is None
        assert await db.get(Folder, UUID(child["id"])) is None
        assert (
            await db.scalar(select(Share.id).where(Share.resource_id == UUID(root["id"]))) is None
        )
        assert (
            await db.scalar(select(LinkShare.id).where(LinkShare.resource_id == UUID(child["id"])))
            is None
        )


@pytest.mark.asyncio
async def test_permanent_folder_delete_removes_subtree_and_shares(drive_client, tracked_emails):
    client, storage = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    root = await _create_folder(client, headers, "Delete forever")
    child = await _create_folder(client, headers, "Nested forever", root["id"])

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.folder import Folder
    from app.models.link_share import LinkShare
    from app.models.share import Share

    file = _file(user_id, "inside.bin", folder_id=UUID(child["id"]), size_bytes=7)
    async with AsyncSessionFactory() as db:
        db.add(file)
        await db.flush()
        db.add_all(
            [
                Share(
                    resource_type="folder",
                    resource_id=UUID(child["id"]),
                    shared_by_id=user_id,
                    shared_with_id=user_id,
                    role="viewer",
                ),
                LinkShare(
                    token_hash=f"hash-{uuid4().hex}",
                    resource_type="folder",
                    resource_id=UUID(root["id"]),
                    created_by_id=user_id,
                ),
            ]
        )
        await db.commit()
        file_id = file.id
        storage_key = file.storage_key

    storage.objects[storage_key] = b"payload"
    assert (await client.delete(f"{FOLDERS}/{root['id']}", headers=headers)).status_code == 204
    response = await client.delete(
        f"{TRASH}/folders/{root['id']}",
        headers=await _csrf_headers(client),
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"deleted_files": 1, "deleted_folders": 2}
    assert storage_key not in storage.objects

    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is None
        assert await db.get(Folder, UUID(root["id"])) is None
        assert await db.get(Folder, UUID(child["id"])) is None
        assert (
            await db.scalar(select(Share.id).where(Share.resource_id == UUID(child["id"]))) is None
        )
        assert (
            await db.scalar(select(LinkShare.id).where(LinkShare.resource_id == UUID(root["id"])))
            is None
        )


@pytest.mark.asyncio
async def test_empty_trash_waits_for_pending_upload_url_expiry(drive_client, tracked_emails):
    client, storage = drive_client
    profile = await _register(client, tracked_emails)
    user_id = UUID(profile["id"])
    headers = await _csrf_headers(client)
    folder = await _create_folder(client, headers, "Pending upload parent")

    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    pending = _file(
        user_id,
        "pending.bin",
        folder_id=UUID(folder["id"]),
        size_bytes=5,
    )
    pending.status = "pending"
    pending.upload_expires_at = datetime.now(UTC) + timedelta(minutes=5)
    async with AsyncSessionFactory() as db:
        db.add(pending)
        await db.commit()
        file_id = pending.id
        storage_key = pending.storage_key

    storage.objects[storage_key] = b"upload"
    trashed = await client.delete(f"{FOLDERS}/{folder['id']}", headers=headers)
    assert trashed.status_code == 204
    response = await client.delete(TRASH, headers=await _csrf_headers(client))
    assert response.status_code == 409
    assert storage_key in storage.objects
    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is not None

    async with AsyncSessionFactory() as db:
        stored = await db.get(File, file_id)
        assert stored is not None
        stored.upload_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await db.commit()

    deleted = await client.delete(TRASH, headers=await _csrf_headers(client))
    assert deleted.status_code == 200
    assert storage_key not in storage.objects
    async with AsyncSessionFactory() as db:
        assert await db.get(File, file_id) is None
