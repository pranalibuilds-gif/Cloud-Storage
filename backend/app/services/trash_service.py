from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.recursive import folder_subtree_cte
from app.integrations.storage import StorageClient, StorageError
from app.models.file import File
from app.models.file_version import FileVersion
from app.models.folder import Folder
from app.models.link_share import LinkShare
from app.models.share import Share
from app.models.user import User
from app.services.activity_service import record_activity
from app.services.permission_service import (
    require_file_access,
    require_folder_access,
)


class TrashItemNotFoundError(LookupError):
    pass


class ActiveUploadReservationError(ValueError):
    pass


@dataclass(frozen=True)
class TrashContents:
    folders: list[Folder]
    files: list[File]


@dataclass(frozen=True)
class TrashDeleteResult:
    deleted_files: int
    deleted_folders: int


async def trash_file(db: AsyncSession, user: User, file_id: UUID) -> File:
    async with db.begin():
        file = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.status == "active",
                File.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if file is None:
            raise TrashItemNotFoundError("Active file not found")
        await require_file_access(db, file, user.id, write=True)
        file.deleted_at = datetime.now(UTC)
        file.trashed_by_cascade = False
        await db.flush()
        await record_activity(
            db,
            owner_id=file.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="file.trash",
            resource_type="file",
            resource_id=file.id,
        )
        await db.refresh(file)
    return file


async def trash_folder(db: AsyncSession, user: User, folder_id: UUID) -> Folder:
    async with db.begin():
        folder = await db.scalar(
            select(Folder)
            .where(
                Folder.id == folder_id,
                Folder.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if folder is None:
            raise TrashItemNotFoundError("Active folder not found")
        await require_folder_access(db, folder, user.id, write=True)

        now = datetime.now(UTC)
        subtree = folder_subtree_cte(folder.id)
        subtree_ids = select(subtree.c.id)
        await db.execute(
            update(Folder)
            .where(
                Folder.owner_id == folder.owner_id,
                Folder.id.in_(subtree_ids),
                Folder.id != folder.id,
                Folder.deleted_at.is_(None),
            )
            .values(deleted_at=now, trashed_by_cascade=True)
        )
        await db.execute(
            update(File)
            .where(
                File.owner_id == folder.owner_id,
                File.folder_id.in_(subtree_ids),
                File.deleted_at.is_(None),
            )
            .values(deleted_at=now, trashed_by_cascade=True)
        )
        folder.deleted_at = now
        folder.trashed_by_cascade = False
        await db.flush()
        await record_activity(
            db,
            owner_id=folder.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="folder.trash",
            resource_type="folder",
            resource_id=folder.id,
        )
        await db.refresh(folder)
    return folder


async def list_trash(db: AsyncSession, user: User) -> TrashContents:
    folders = list(
        await db.scalars(
            select(Folder)
            .where(
                Folder.owner_id == user.id,
                Folder.deleted_at.is_not(None),
                Folder.trashed_by_cascade.is_(False),
            )
            .order_by(Folder.deleted_at.desc(), Folder.name)
        )
    )
    files = list(
        await db.scalars(
            select(File)
            .where(
                File.owner_id == user.id,
                File.deleted_at.is_not(None),
                File.trashed_by_cascade.is_(False),
            )
            .order_by(File.deleted_at.desc(), File.name)
        )
    )
    return TrashContents(folders, files)


async def restore_file(db: AsyncSession, user: User, file_id: UUID) -> File:
    async with db.begin():
        file = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.owner_id == user.id,
                File.deleted_at.is_not(None),
            )
            .with_for_update()
        )
        if file is None:
            raise TrashItemNotFoundError("Trashed file not found")
        if file.folder_id is not None:
            parent = await db.scalar(
                select(Folder)
                .where(
                    Folder.id == file.folder_id,
                    Folder.owner_id == file.owner_id,
                    Folder.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if parent is None:
                file.folder_id = None
        file.deleted_at = None
        file.trashed_by_cascade = False
        await db.flush()
        await record_activity(
            db,
            owner_id=file.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="file.restore",
            resource_type="file",
            resource_id=file.id,
        )
        await db.refresh(file)
    return file


async def restore_folder(db: AsyncSession, user: User, folder_id: UUID) -> Folder:
    async with db.begin():
        folder = await db.scalar(
            select(Folder)
            .where(
                Folder.id == folder_id,
                Folder.owner_id == user.id,
                Folder.deleted_at.is_not(None),
            )
            .with_for_update()
        )
        if folder is None:
            raise TrashItemNotFoundError("Trashed folder not found")

        if folder.parent_id is not None:
            parent = await db.scalar(
                select(Folder)
                .where(
                    Folder.id == folder.parent_id,
                    Folder.owner_id == folder.owner_id,
                    Folder.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if parent is None:
                folder.parent_id = None

        subtree = folder_subtree_cte(folder.id)
        subtree_ids = select(subtree.c.id)
        now_deleted = Folder.deleted_at.is_not(None)
        await db.execute(
            update(Folder)
            .where(
                Folder.owner_id == folder.owner_id,
                Folder.id.in_(subtree_ids),
                Folder.id != folder.id,
                now_deleted,
                Folder.trashed_by_cascade.is_(True),
            )
            .values(deleted_at=None, trashed_by_cascade=False)
        )
        await db.execute(
            update(File)
            .where(
                File.owner_id == folder.owner_id,
                File.folder_id.in_(subtree_ids),
                File.deleted_at.is_not(None),
                File.trashed_by_cascade.is_(True),
            )
            .values(deleted_at=None, trashed_by_cascade=False)
        )
        folder.deleted_at = None
        folder.trashed_by_cascade = False
        await db.flush()
        await record_activity(
            db,
            owner_id=folder.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="folder.restore",
            resource_type="folder",
            resource_id=folder.id,
        )
        await db.refresh(folder)
    return folder


async def permanently_delete_file(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
) -> None:
    async with db.begin():
        file = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.owner_id == user.id,
                File.deleted_at.is_not(None),
            )
            .with_for_update()
        )
        if file is None:
            raise TrashItemNotFoundError("Trashed file not found")
        _ensure_upload_urls_expired([file])
        version_keys = list(
            await db.scalars(select(FileVersion.storage_key).where(FileVersion.file_id == file.id))
        )
        await _delete_objects(storage, [file.storage_key, *version_keys])
        await _delete_share_rows(db, [file.id], [])
        await db.delete(file)


async def permanently_delete_folder(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    folder_id: UUID,
) -> TrashDeleteResult:
    async with db.begin():
        root = await db.scalar(
            select(Folder)
            .where(
                Folder.id == folder_id,
                Folder.owner_id == user.id,
                Folder.deleted_at.is_not(None),
            )
            .with_for_update()
        )
        if root is None:
            raise TrashItemNotFoundError("Trashed folder not found")
        folders, files = await _load_subtree_resources(db, user.id, root.id)
        result = await _delete_folder_resources(db, storage, folders, files)
    return result


async def empty_trash(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
) -> TrashDeleteResult:
    async with db.begin():
        trashed_roots = (
            select(Folder.id.label("id"))
            .where(Folder.owner_id == user.id, Folder.deleted_at.is_not(None))
            .cte("trashed_folder_roots", recursive=True)
        )
        subtree = trashed_roots.union(
            select(Folder.id.label("id")).join(
                trashed_roots,
                and_(
                    Folder.parent_id == trashed_roots.c.id,
                    Folder.owner_id == user.id,
                ),
            )
        )
        folders = list(
            await db.scalars(
                select(Folder)
                .where(Folder.owner_id == user.id, Folder.id.in_(select(subtree.c.id)))
                .with_for_update()
            )
        )
        subtree_ids = select(subtree.c.id)
        files = list(
            await db.scalars(
                select(File)
                .where(
                    File.owner_id == user.id,
                    or_(
                        File.deleted_at.is_not(None),
                        File.folder_id.in_(subtree_ids),
                    ),
                )
                .with_for_update()
            )
        )
        result = await _delete_folder_resources(db, storage, folders, files)
    return result


async def _load_subtree_resources(
    db: AsyncSession,
    owner_id: UUID,
    root_id: UUID,
) -> tuple[list[Folder], list[File]]:
    subtree = folder_subtree_cte(root_id)
    subtree_ids = select(subtree.c.id)
    folders = list(
        await db.scalars(
            select(Folder)
            .where(Folder.owner_id == owner_id, Folder.id.in_(subtree_ids))
            .with_for_update()
        )
    )
    files = list(
        await db.scalars(
            select(File)
            .where(File.owner_id == owner_id, File.folder_id.in_(subtree_ids))
            .with_for_update()
        )
    )
    return folders, files


async def _delete_folder_resources(
    db: AsyncSession,
    storage: StorageClient,
    folders: list[Folder],
    files: list[File],
) -> TrashDeleteResult:
    folder_ids = [folder.id for folder in folders]
    file_ids = [file.id for file in files]
    _ensure_upload_urls_expired(files)
    version_keys = (
        list(
            await db.scalars(
                select(FileVersion.storage_key).where(FileVersion.file_id.in_(file_ids))
            )
        )
        if file_ids
        else []
    )
    storage_keys = [file.storage_key for file in files]
    storage_keys.extend(version_keys)
    await _delete_objects(storage, storage_keys)
    await _delete_share_rows(db, file_ids, folder_ids)
    if file_ids:
        await db.execute(delete(File).where(File.id.in_(file_ids)))
    if folder_ids:
        await db.execute(update(Folder).where(Folder.id.in_(folder_ids)).values(parent_id=None))
        await db.execute(delete(Folder).where(Folder.id.in_(folder_ids)))
    return TrashDeleteResult(len(file_ids), len(folder_ids))


async def _delete_objects(storage: StorageClient, storage_keys: list[str]) -> None:
    for storage_key in storage_keys:
        if not await storage.delete_object(storage_key):
            raise StorageError("Object storage did not confirm permanent deletion")


def _ensure_upload_urls_expired(files: list[File]) -> None:
    now = datetime.now(UTC)
    if any(
        file.status == "pending"
        and file.upload_expires_at is not None
        and file.upload_expires_at > now
        for file in files
    ):
        raise ActiveUploadReservationError(
            "Wait for pending upload URLs to expire before permanently deleting these items"
        )


async def _delete_share_rows(
    db: AsyncSession,
    file_ids: list[UUID],
    folder_ids: list[UUID],
) -> None:
    resource_filters = []
    if file_ids:
        resource_filters.append(
            and_(Share.resource_type == "file", Share.resource_id.in_(file_ids))
        )
        link_filters = [
            and_(LinkShare.resource_type == "file", LinkShare.resource_id.in_(file_ids))
        ]
    else:
        link_filters = []
    if folder_ids:
        resource_filters.append(
            and_(Share.resource_type == "folder", Share.resource_id.in_(folder_ids))
        )
        link_filters.append(
            and_(LinkShare.resource_type == "folder", LinkShare.resource_id.in_(folder_ids))
        )
    if resource_filters:
        await db.execute(delete(Share).where(or_(*resource_filters)))
    if link_filters:
        await db.execute(delete(LinkShare).where(or_(*link_filters)))
