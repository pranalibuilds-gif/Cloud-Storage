import inspect
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AccessRole, get_folder_role
from app.integrations.storage import StorageClient, StorageError
from app.models.file import File
from app.models.folder import Folder
from app.models.multipart_upload import MultipartUpload
from app.models.user import User
from app.services.permission_service import (
    FolderPermissionDeniedError,
)
from app.services.quota_service import (
    FileSizeLimitError,
    FolderUnavailableError,
    QuotaExceededError,
    get_user_used_bytes,
)

MIN_MULTIPART_SIZE_BYTES = 104_857_600
MULTIPART_RESERVATION_MINUTES = 15


class MultipartUploadNotFoundError(LookupError):
    pass


class MultipartUploadExpiredError(ValueError):
    pass


class MultipartUploadStatusError(ValueError):
    pass


class InvalidMultipartPartsError(ValueError):
    pass


class MultipartObjectSizeMismatchError(ValueError):
    pass


async def _require_multipart_access(
    db: AsyncSession,
    file: File,
    user_id: UUID,
) -> None:
    if file.owner_id == user_id:
        return
    role = (
        await get_folder_role(db, user_id, file.folder_id) if file.folder_id is not None else None
    )
    if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
        raise FolderPermissionDeniedError("File is not available for write")


@dataclass(frozen=True)
class MultipartInitResult:
    multipart_upload_id: str
    file: File
    expires_at: datetime


@dataclass(frozen=True)
class MultipartPartURLResult:
    url: str
    expires_in: int


async def _call_storage(operation: Any, *args: object, **kwargs: object) -> Any:
    result = operation(*args, **kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


async def init_multipart_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    filename: str,
    mime_type: str,
    size_bytes: int,
    folder_id: UUID | None,
) -> MultipartInitResult:
    if size_bytes <= MIN_MULTIPART_SIZE_BYTES:
        raise FileSizeLimitError(MIN_MULTIPART_SIZE_BYTES)

    owner_id = user.id
    if folder_id is not None:
        async with db.begin():
            folder = await db.scalar(
                select(Folder)
                .where(Folder.id == folder_id, Folder.deleted_at.is_(None))
                .with_for_update()
            )
            if folder is None:
                raise FolderUnavailableError("Folder does not exist")
            role = await get_folder_role(db, user.id, folder.id)
            if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
                raise FolderPermissionDeniedError("Folder is not available for upload")
            owner_id = folder.owner_id

    async with db.begin():
        owner = await db.scalar(select(User).where(User.id == owner_id).with_for_update())
        if owner is None:
            raise FolderUnavailableError("Storage owner does not exist")

        used_bytes = await get_user_used_bytes(db, owner_id)
        if used_bytes + size_bytes > owner.quota_limit_bytes:
            raise QuotaExceededError(used_bytes, size_bytes, owner.quota_limit_bytes)

        file_id = uuid4()
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=MULTIPART_RESERVATION_MINUTES)
        file = File(
            id=file_id,
            owner_id=owner_id,
            folder_id=folder_id,
            name=filename,
            mime_type=mime_type,
            size_bytes=size_bytes,
            storage_key=f"users/{owner_id}/{file_id}",
            status="pending",
            upload_expires_at=expires_at,
        )
        db.add(file)
        await db.flush()

        multipart_upload_id = await _call_storage(
            storage.create_multipart_upload,
            file.storage_key,
            mime_type,
        )
        if not isinstance(multipart_upload_id, str) or not multipart_upload_id:
            raise StorageError("Object storage did not return a multipart upload ID")

        multipart = MultipartUpload(
            file_id=file.id,
            owner_id=owner_id,
            upload_id=multipart_upload_id,
            storage_key=file.storage_key,
            declared_size_bytes=size_bytes,
            status="pending",
            expires_at=expires_at,
        )
        db.add(multipart)
        await db.flush()
        await db.refresh(file)

    return MultipartInitResult(
        multipart_upload_id=multipart_upload_id,
        file=file,
        expires_at=expires_at,
    )


async def get_multipart_part_url(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    multipart_upload_id: str,
    part_number: int,
) -> MultipartPartURLResult:
    async with db.begin():
        multipart = await db.scalar(
            select(MultipartUpload)
            .where(MultipartUpload.upload_id == multipart_upload_id)
            .with_for_update()
        )
        if multipart is None:
            raise MultipartUploadNotFoundError("Multipart upload not found")
        if multipart.status != "pending":
            raise MultipartUploadStatusError("Multipart upload is not pending")
        if multipart.expires_at <= datetime.now(UTC):
            raise MultipartUploadExpiredError("Multipart upload reservation has expired")
        file = await db.get(File, multipart.file_id)
        if file is None:
            raise MultipartUploadNotFoundError("Multipart target file not found")
        await _require_multipart_access(db, file, user.id)

    url = await _call_storage(
        storage.generate_presigned_part_url,
        multipart.storage_key,
        multipart.upload_id,
        part_number,
        900,
    )
    return MultipartPartURLResult(url=str(url), expires_in=900)


async def complete_multipart_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    multipart_upload_id: str,
    parts: list[dict[str, object]],
) -> File:
    if not parts:
        raise InvalidMultipartPartsError("At least one multipart part is required")

    part_numbers = [int(part["PartNumber"]) for part in parts]
    if (
        len(part_numbers) != len(set(part_numbers))
        or part_numbers != sorted(part_numbers)
        or any(part_number < 1 or part_number > 10_000 for part_number in part_numbers)
    ):
        raise InvalidMultipartPartsError("Multipart parts must be unique and in ascending order")
    if any(not str(part["ETag"]).strip() for part in parts):
        raise InvalidMultipartPartsError("Every multipart part must include a non-empty ETag")

    async with db.begin():
        multipart = await db.scalar(
            select(MultipartUpload)
            .where(MultipartUpload.upload_id == multipart_upload_id)
            .with_for_update()
        )
        if multipart is None:
            raise MultipartUploadNotFoundError("Multipart upload not found")
        if multipart.status == "completed":
            file = await db.get(File, multipart.file_id)
            if file is not None:
                await _require_multipart_access(db, file, user.id)
                return file
        if multipart.status != "pending":
            raise MultipartUploadStatusError("Multipart upload is not pending")
        if multipart.expires_at <= datetime.now(UTC):
            raise MultipartUploadExpiredError("Multipart upload reservation has expired")
        file = await db.get(File, multipart.file_id)
        if file is None:
            raise MultipartUploadNotFoundError("Multipart target file not found")
        await _require_multipart_access(db, file, user.id)

    etag = await _call_storage(
        storage.complete_multipart_upload,
        multipart.storage_key,
        multipart.upload_id,
        parts,
    )
    if isinstance(etag, str) and not etag:
        raise StorageError("Object storage did not return a completed ETag")

    metadata = await storage.head_object(multipart.storage_key)
    if metadata is None:
        raise MultipartUploadStatusError("Completed multipart object does not exist")
    if metadata.content_length != file.size_bytes:
        await storage.delete_object(multipart.storage_key)
        raise MultipartObjectSizeMismatchError(
            f"Completed object size {metadata.content_length} does not match "
            f"reserved size {file.size_bytes}"
        )

    async with db.begin():
        multipart = await db.scalar(
            select(MultipartUpload)
            .where(MultipartUpload.upload_id == multipart_upload_id)
            .with_for_update()
        )
        if multipart is None:
            raise MultipartUploadNotFoundError("Multipart upload not found")
        if multipart.status == "completed":
            completed_file = await db.get(File, multipart.file_id)
            if completed_file is not None:
                return completed_file
        if multipart.status != "pending":
            raise MultipartUploadStatusError("Multipart upload is not pending")
        file = await db.scalar(select(File).where(File.id == multipart.file_id).with_for_update())
        if file is None:
            raise MultipartUploadNotFoundError("Multipart target file not found")
        file.status = "active"
        file.upload_expires_at = None
        multipart.status = "completed"
        await db.flush()
        await db.refresh(file)
    return file


async def abort_multipart_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    multipart_upload_id: str,
) -> bool:
    async with db.begin():
        multipart = await db.scalar(
            select(MultipartUpload)
            .where(MultipartUpload.upload_id == multipart_upload_id)
            .with_for_update()
        )
        if multipart is None:
            raise MultipartUploadNotFoundError("Multipart upload not found")
        if multipart.status == "aborted":
            return True
        if multipart.status != "pending":
            raise MultipartUploadStatusError("Multipart upload is not pending or aborted")
        file = await db.get(File, multipart.file_id)
        if file is None:
            raise MultipartUploadNotFoundError("Multipart target file not found")
        await _require_multipart_access(db, file, user.id)

    aborted = await _call_storage(
        storage.abort_multipart_upload,
        multipart.storage_key,
        multipart.upload_id,
    )
    if aborted is False:
        raise StorageError("Object storage did not confirm multipart abort")

    async with db.begin():
        multipart = await db.scalar(
            select(MultipartUpload)
            .where(MultipartUpload.upload_id == multipart_upload_id)
            .with_for_update()
        )
        if multipart is None:
            raise MultipartUploadNotFoundError("Multipart upload not found")
        if multipart.status == "aborted":
            return True
        if multipart.status != "pending":
            raise MultipartUploadStatusError("Multipart upload is not pending")
        file = await db.scalar(select(File).where(File.id == multipart.file_id).with_for_update())
        if file is not None:
            await db.delete(file)
        multipart.status = "aborted"
        await db.flush()
    return True
