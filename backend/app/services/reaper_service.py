import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.storage import StorageClient, StorageError
from app.models.file import File

logger = logging.getLogger(__name__)


async def cleanup_expired_uploads(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
) -> int:
    async with session_factory() as db:
        expired_ids = list(
            await db.scalars(
                select(File.id).where(
                    File.status == "pending",
                    File.upload_expires_at <= func.now(),
                )
            )
        )

    cleaned = 0
    for file_id in expired_ids:
        if await _cleanup_one(session_factory, storage, file_id):
            cleaned += 1
    return cleaned


async def _cleanup_one(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
    file_id: UUID,
) -> bool:
    async with session_factory() as db:
        async with db.begin():
            file = await db.scalar(
                select(File)
                .where(
                    File.id == file_id,
                    File.status == "pending",
                    File.upload_expires_at <= func.now(),
                )
                .with_for_update(skip_locked=True)
            )
            if file is None:
                return False
            try:
                deleted = await storage.delete_object(file.storage_key)
            except StorageError:
                logger.exception("Failed to remove expired upload %s from object storage", file_id)
                return False
            if not deleted:
                logger.error(
                    "Storage adapter did not confirm deletion for expired upload %s",
                    file_id,
                )
                return False
            await db.delete(file)
            return True
