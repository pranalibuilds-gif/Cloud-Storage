from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AccessRole, get_folder_role
from app.integrations.storage import (
    PREVIEWABLE_MIME_TYPES,
    StorageClient,
    StorageError,
)
from app.models.file import File
from app.models.folder import Folder
from app.models.user import User
from app.services.permission_service import (
    FolderPermissionDeniedError,
    require_file_access,
    require_folder_access,
)
from app.services.quota_service import reserve_quota_and_create_pending_file


class FileNotFoundError(LookupError):
    pass


class UploadExpiredError(ValueError):
    pass


class UploadedObjectMissingError(ValueError):
    pass


class UploadedObjectSizeMismatchError(ValueError):
    pass


@dataclass(frozen=True)
class UploadInitResult:
    file: File
    upload_url: str
    expires_at: datetime


@dataclass(frozen=True)
class FileAccessResult:
    url: str
    expires_in: int
    previewable: bool


async def init_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    filename: str,
    mime_type: str,
    size_bytes: int,
    folder_id: UUID | None,
) -> UploadInitResult:
    file = await reserve_quota_and_create_pending_file(
        db=db,
        uploader_id=user.id,
        filename=filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        folder_id=folder_id,
    )
    try:
        upload_url = storage.generate_presigned_put(
            file.storage_key,
            file.mime_type,
            file.size_bytes,
            expires_in=900,
        )
    except StorageError:
        await cancel_upload_reservation(db, file.owner_id, file.id)
        raise
    if file.upload_expires_at is None:
        raise RuntimeError("Pending upload reservation is missing its expiration")
    return UploadInitResult(
        file=file,
        upload_url=upload_url,
        expires_at=file.upload_expires_at,
    )


async def complete_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
) -> File:
    async with db.begin():
        pending = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.status == "pending",
                File.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if pending is None:
            raise FileNotFoundError("Pending upload not found")
        if pending.owner_id != user.id:
            role = (
                await get_folder_role(db, user.id, pending.folder_id)
                if pending.folder_id is not None
                else None
            )
            if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
                raise FolderPermissionDeniedError("Upload is not available for completion")
        now = datetime.now(UTC)
        if pending.upload_expires_at is None or pending.upload_expires_at <= now:
            raise UploadExpiredError("Upload reservation has expired")
        storage_key = pending.storage_key
        expected_size = pending.size_bytes

    metadata = await storage.head_object(storage_key)
    if metadata is None:
        raise UploadedObjectMissingError("Uploaded object does not exist")
    if metadata.content_length != expected_size:
        deleted = await storage.delete_object(storage_key)
        if not deleted:
            raise StorageError("Unable to remove the uploaded object after a size mismatch")
        async with db.begin():
            mismatched = await db.scalar(
                select(File)
                .where(
                    File.id == file_id,
                    File.status == "pending",
                )
                .with_for_update()
            )
            if mismatched is not None:
                await db.delete(mismatched)
        raise UploadedObjectSizeMismatchError(
            f"Uploaded object size {metadata.content_length} does not match "
            f"reserved size {expected_size}"
        )

    async with db.begin():
        file = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if file is None:
            raise FileNotFoundError("Upload reservation no longer exists")
        if file.status == "active":
            await require_file_access(db, file, user.id, write=True)
            return file
        if file.status != "pending":
            raise FileNotFoundError("Pending upload not found")
        if file.upload_expires_at is None or file.upload_expires_at <= datetime.now(UTC):
            raise UploadExpiredError("Upload reservation has expired")
        file.status = "active"
        file.upload_expires_at = None
        await db.flush()
        await db.refresh(file)
    return file


async def get_active_file(
    db: AsyncSession,
    user: User,
    file_id: UUID,
) -> File:
    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
    )
    if file is None:
        raise FileNotFoundError("File not found")
    await require_file_access(db, file, user.id)
    return file


async def get_file_access_url(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
    inline: bool = False,
) -> FileAccessResult:
    file = await get_active_file(db, user, file_id)
    normalized_mime = file.mime_type.split(";", maxsplit=1)[0].strip().lower()
    previewable = normalized_mime in PREVIEWABLE_MIME_TYPES
    expires_in = 300
    url = storage.generate_presigned_get(
        file.storage_key,
        file.name,
        file.mime_type,
        inline=inline and previewable,
        expires_in=expires_in,
    )
    return FileAccessResult(url=url, expires_in=expires_in, previewable=previewable)


async def update_file_metadata(
    db: AsyncSession,
    user: User,
    file_id: UUID,
    name: str | None = None,
    is_starred: bool | None = None,
    folder_id: UUID | None = None,
    move_requested: bool = False,
) -> File:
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
            raise FileNotFoundError("File not found")
        await require_file_access(db, file, user.id, write=True)
        if move_requested and folder_id != file.folder_id:
            if folder_id is not None:
                target = await db.scalar(
                    select(Folder)
                    .where(Folder.id == folder_id, Folder.deleted_at.is_(None))
                    .with_for_update()
                )
                if target is None:
                    raise FileNotFoundError("Destination folder not found")
                await require_folder_access(db, target, user.id, write=True)
                if target.owner_id != file.owner_id:
                    raise FolderPermissionDeniedError(
                        "Files cannot be moved between different owners"
                    )
            elif file.owner_id != user.id:
                raise FolderPermissionDeniedError(
                    "Shared files cannot be moved to another owner's root"
                )
            file.folder_id = folder_id
        if name is not None:
            file.name = name
        if is_starred is not None:
            file.is_starred = is_starred
        await db.flush()
        await db.refresh(file)
    return file


async def move_file(
    db: AsyncSession,
    user: User,
    file_id: UUID,
    target_folder_id: UUID | None,
) -> File:
    return await update_file_metadata(
        db,
        user,
        file_id,
        folder_id=target_folder_id,
        move_requested=True,
    )


async def cancel_upload_reservation(
    db: AsyncSession,
    owner_id: UUID,
    file_id: UUID,
) -> bool:
    async with db.begin():
        file = await db.scalar(
            select(File)
            .where(
                File.id == file_id,
                File.owner_id == owner_id,
                File.status == "pending",
            )
            .with_for_update()
        )
        if file is None:
            return False
        await db.delete(file)
        return True
