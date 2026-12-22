from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.storage import PREVIEWABLE_MIME_TYPES, StorageClient, StorageError
from app.models.file import File
from app.models.file_version import FileVersion
from app.models.multipart_upload import MultipartUpload
from app.models.user import User
from app.services.permission_service import require_file_access
from app.services.quota_service import (
    FolderUnavailableError,
    QuotaExceededError,
    get_user_used_bytes,
)

VERSION_RESERVATION_MINUTES = 15


class VersionNotFoundError(LookupError):
    pass


class VersionUploadExpiredError(ValueError):
    pass


class VersionUploadMissingError(ValueError):
    pass


class VersionUploadSizeMismatchError(ValueError):
    pass


@dataclass(frozen=True)
class VersionInitResult:
    version_id: UUID
    upload_url: str
    expires_at: datetime


@dataclass(frozen=True)
class VersionAccessResult:
    url: str
    expires_in: int
    previewable: bool


async def list_versions(db: AsyncSession, user: User, file_id: UUID) -> list[FileVersion]:
    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
    )
    if file is None:
        raise VersionNotFoundError("File not found")
    await require_file_access(db, file, user.id)
    versions = list(
        await db.scalars(
            select(FileVersion)
            .where(FileVersion.file_id == file_id)
            .order_by(FileVersion.version_number.desc())
        )
    )
    return versions


async def init_version_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
    size_bytes: int,
    mime_type: str,
) -> VersionInitResult:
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
            raise VersionNotFoundError("File not found")
        await require_file_access(db, file, user.id, write=True)

        owner = await db.scalar(select(User).where(User.id == file.owner_id).with_for_update())
        if owner is None:
            raise FolderUnavailableError("Storage owner does not exist")
        used_bytes = await get_user_used_bytes(db, owner.id)
        if used_bytes + size_bytes > owner.quota_limit_bytes:
            raise QuotaExceededError(used_bytes, size_bytes, owner.quota_limit_bytes)

        version_id = uuid4()
        storage_key = f"users/{file.owner_id}/{file.id}/versions/{version_id}"
        expires_at = datetime.now(UTC) + timedelta(minutes=VERSION_RESERVATION_MINUTES)
        upload_url = storage.generate_presigned_put(
            storage_key,
            mime_type,
            size_bytes,
            expires_in=900,
        )
        reservation = MultipartUpload(
            file_id=file.id,
            owner_id=file.owner_id,
            upload_id=f"version-{version_id}",
            storage_key=storage_key,
            declared_size_bytes=size_bytes,
            mime_type=mime_type,
            status="pending",
            expires_at=expires_at,
        )
        db.add(reservation)
        await db.flush()
    return VersionInitResult(version_id, upload_url, expires_at)


async def complete_version_upload(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
    version_id: UUID,
) -> FileVersion:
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
            raise VersionNotFoundError("File not found")
        await require_file_access(db, file, user.id, write=True)
        reservation = await db.scalar(
            select(MultipartUpload)
            .where(
                MultipartUpload.file_id == file_id,
                MultipartUpload.upload_id == f"version-{version_id}",
                MultipartUpload.status == "pending",
            )
            .with_for_update()
        )
        if reservation is None:
            raise VersionNotFoundError("Version upload reservation not found")
        if reservation.expires_at <= datetime.now(UTC):
            raise VersionUploadExpiredError("Version upload reservation has expired")
        owner = await db.scalar(select(User).where(User.id == file.owner_id).with_for_update())
        if owner is None:
            raise FolderUnavailableError("Storage owner does not exist")
        storage_key = reservation.storage_key
        expected_size = reservation.declared_size_bytes

    metadata = await storage.head_object(storage_key)
    if metadata is None:
        raise VersionUploadMissingError("Uploaded version object does not exist")
    if metadata.content_length != expected_size:
        raise VersionUploadSizeMismatchError(
            f"Uploaded version size {metadata.content_length} does not match "
            f"reserved size {expected_size}"
        )

    async with db.begin():
        file = await db.scalar(select(File).where(File.id == file_id).with_for_update())
        owner = await db.scalar(select(User).where(User.id == file.owner_id).with_for_update())
        if owner is None:
            raise FolderUnavailableError("Storage owner does not exist")
        reservation = await db.scalar(
            select(MultipartUpload)
            .where(
                MultipartUpload.file_id == file_id,
                MultipartUpload.upload_id == f"version-{version_id}",
            )
            .with_for_update()
        )
        if reservation is None:
            raise VersionNotFoundError("Version upload reservation not found")
        if reservation.status == "completed":
            existing = await db.scalar(
                select(FileVersion).where(
                    FileVersion.id == version_id,
                    FileVersion.file_id == file_id,
                )
            )
            if existing is not None:
                return existing
        if reservation.status != "pending":
            raise VersionNotFoundError("Version upload is no longer pending")

        next_number = await db.scalar(
            select(func.coalesce(func.max(FileVersion.version_number), 0)).where(
                FileVersion.file_id == file_id
            )
        )
        version = FileVersion(
            id=version_id,
            file_id=file_id,
            version_number=int(next_number or 0) + 1,
            storage_key=reservation.storage_key,
            size_bytes=reservation.declared_size_bytes,
            mime_type=reservation.mime_type or file.mime_type,
            created_by_id=user.id,
        )

        retained = list(
            await db.scalars(
                select(FileVersion)
                .where(FileVersion.file_id == file_id)
                .order_by(FileVersion.version_number.asc())
            )
        )
        evicted = retained[: max(0, len(retained) + 1 - 5)]
        for old_version in evicted:
            deleted = await storage.delete_object(old_version.storage_key)
            if not deleted:
                raise StorageError("Object storage did not confirm version eviction")
            await db.delete(old_version)

        db.add(version)
        await db.flush()
        file.storage_key = version.storage_key
        file.size_bytes = version.size_bytes
        file.mime_type = version.mime_type
        reservation.status = "completed"
        await db.flush()
        await db.refresh(version)
    return version


async def restore_version(
    db: AsyncSession,
    user: User,
    file_id: UUID,
    version_id: UUID,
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
            raise VersionNotFoundError("File not found")
        await require_file_access(db, file, user.id, write=True)
        version = await db.scalar(
            select(FileVersion)
            .where(
                FileVersion.id == version_id,
                FileVersion.file_id == file_id,
            )
            .with_for_update()
        )
        if version is None:
            raise VersionNotFoundError("File version not found")
        file.storage_key = version.storage_key
        file.size_bytes = version.size_bytes
        file.mime_type = version.mime_type
        await db.flush()
        await db.refresh(file)
    return file


async def get_version_access_url(
    db: AsyncSession,
    storage: StorageClient,
    user: User,
    file_id: UUID,
    version_id: UUID,
    inline: bool = False,
) -> VersionAccessResult:
    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
    )
    if file is None:
        raise VersionNotFoundError("File not found")
    await require_file_access(db, file, user.id)
    version = await db.scalar(
        select(FileVersion).where(
            FileVersion.id == version_id,
            FileVersion.file_id == file_id,
        )
    )
    if version is None:
        raise VersionNotFoundError("File version not found")

    normalized_mime = version.mime_type.split(";", maxsplit=1)[0].strip().lower()
    previewable = normalized_mime in PREVIEWABLE_MIME_TYPES
    expires_in = 300
    url = storage.generate_presigned_get(
        version.storage_key,
        file.name,
        version.mime_type,
        inline=inline and previewable,
        expires_in=expires_in,
    )
    return VersionAccessResult(url, expires_in, previewable)
