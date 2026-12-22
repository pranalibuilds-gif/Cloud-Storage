from datetime import timedelta
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.integrations.storage import StorageClient, StorageError
from app.models.activity import Activity
from app.models.file import File
from app.models.file_version import FileVersion
from app.models.folder import Folder


async def prune_old_activities(
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    cutoff = func.now() - timedelta(days=365)
    async with session_factory() as db:
        async with db.begin():
            result = await db.execute(delete(Activity).where(Activity.created_at < cutoff))
            return int(result.rowcount or 0)


async def cleanup_expired_trash(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
) -> int:
    settings = get_settings()
    cutoff_days = settings.trash_retention_days
    async with session_factory() as db:
        file_ids = list(
            await db.scalars(
                select(File.id)
                .where(
                    File.deleted_at.is_not(None),
                    File.deleted_at <= func.now() - timedelta(days=cutoff_days),
                )
                .limit(100)
            )
        )
        folder_ids = list(
            await db.scalars(
                select(Folder.id)
                .where(
                    Folder.deleted_at.is_not(None),
                    Folder.deleted_at <= func.now() - timedelta(days=cutoff_days),
                    Folder.trashed_by_cascade.is_(False),
                )
                .limit(100)
            )
        )

    cleaned = 0
    for file_id in file_ids:
        if await _delete_trashed_file(session_factory, storage, file_id):
            cleaned += 1
    for folder_id in folder_ids:
        if await _delete_trashed_folder(session_factory, storage, folder_id):
            cleaned += 1
    return cleaned


async def _delete_trashed_file(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
    file_id: UUID,
) -> bool:
    settings = get_settings()
    async with session_factory() as db:
        async with db.begin():
            file = await db.scalar(
                select(File)
                .where(
                    File.id == file_id,
                    File.deleted_at.is_not(None),
                    File.deleted_at <= func.now() - timedelta(days=settings.trash_retention_days),
                )
                .with_for_update(skip_locked=True)
            )
            if file is None:
                return False
            version_keys = list(
                await db.scalars(
                    select(FileVersion.storage_key).where(FileVersion.file_id == file.id)
                )
            )
            if not await _delete_storage_keys(storage, [file.storage_key, *version_keys]):
                return False
            await db.delete(file)
            return True


async def _delete_trashed_folder(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
    folder_id: UUID,
) -> bool:
    settings = get_settings()
    async with session_factory() as db:
        async with db.begin():
            folder = await db.scalar(
                select(Folder)
                .where(
                    Folder.id == folder_id,
                    Folder.deleted_at.is_not(None),
                    Folder.deleted_at <= func.now() - timedelta(days=settings.trash_retention_days),
                    Folder.trashed_by_cascade.is_(False),
                )
                .with_for_update(skip_locked=True)
            )
            if folder is None:
                return False
            files = list(
                await db.scalars(
                    select(File).where(
                        File.owner_id == folder.owner_id,
                        File.deleted_at.is_not(None),
                        File.folder_id == folder.id,
                    )
                )
            )
            keys = [file.storage_key for file in files]
            version_keys = (
                list(
                    await db.scalars(
                        select(FileVersion.storage_key).where(
                            FileVersion.file_id.in_([file.id for file in files])
                        )
                    )
                )
                if files
                else []
            )
            keys.extend(version_keys)
            if not await _delete_storage_keys(storage, keys):
                return False
            for file in files:
                await db.delete(file)
            await db.delete(folder)
            return True


async def _delete_storage_keys(storage: StorageClient, keys: list[str]) -> bool:
    try:
        for key in dict.fromkeys(keys):
            if not await storage.delete_object(key):
                return False
        return True
    except StorageError:
        return False
