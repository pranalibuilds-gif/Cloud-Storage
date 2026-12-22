import inspect
import logging
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.storage import StorageClient, StorageError
from app.models.file import File
from app.models.multipart_upload import MultipartUpload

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
                    ~exists().where(
                        MultipartUpload.file_id == File.id,
                        MultipartUpload.status == "pending",
                    ),
                )
            )
        )
        expired_multipart_ids = list(
            await db.scalars(
                select(MultipartUpload.id).where(
                    MultipartUpload.status == "pending",
                    MultipartUpload.expires_at <= func.now(),
                )
            )
        )

    cleaned = 0
    for file_id in expired_ids:
        if await _cleanup_one(session_factory, storage, file_id):
            cleaned += 1
    for multipart_id in expired_multipart_ids:
        if await _cleanup_multipart_one(session_factory, storage, multipart_id):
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


async def _cleanup_multipart_one(
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageClient,
    multipart_id: UUID,
) -> bool:
    async with session_factory() as db:
        async with db.begin():
            multipart = await db.scalar(
                select(MultipartUpload)
                .where(
                    MultipartUpload.id == multipart_id,
                    MultipartUpload.status == "pending",
                    MultipartUpload.expires_at <= func.now(),
                )
                .with_for_update(skip_locked=True)
            )
            if multipart is None:
                return False
            try:
                abort_operation = getattr(storage, "abort_multipart_upload", None)
                if abort_operation is None:
                    result = await storage.delete_object(multipart.storage_key)
                else:
                    result = abort_operation(
                        multipart.storage_key,
                        multipart.upload_id,
                    )
                if inspect.isawaitable(result):
                    aborted = await result
                else:
                    aborted = result
            except StorageError:
                logger.exception(
                    "Failed to abort expired multipart upload %s",
                    multipart_id,
                )
                return False
            if aborted is False:
                logger.error(
                    "Storage adapter did not confirm abort for expired multipart upload %s",
                    multipart_id,
                )
                return False

            if multipart.file_id is not None:
                file = await db.get(File, multipart.file_id)
                if file is not None:
                    await db.delete(file)
            multipart.status = "expired"
            await db.flush()
            return True
