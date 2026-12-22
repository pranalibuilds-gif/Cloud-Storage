from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.permissions import AccessRole, get_folder_role
from app.models.file import File
from app.models.file_version import FileVersion
from app.models.folder import Folder
from app.models.multipart_upload import MultipartUpload
from app.models.user import User
from app.services.permission_service import FolderPermissionDeniedError

UPLOAD_RESERVATION_MINUTES = 15
MIN_QUOTA_BYTES = 0
MAX_QUOTA_BYTES = 1_099_511_627_776


class FileSizeLimitError(ValueError):
    def __init__(self, maximum_bytes: int) -> None:
        self.maximum_bytes = maximum_bytes
        super().__init__(f"File size must be between 1 and {maximum_bytes} bytes")


class QuotaExceededError(ValueError):
    def __init__(self, used_bytes: int, requested_bytes: int, quota_bytes: int) -> None:
        self.used_bytes = used_bytes
        self.requested_bytes = requested_bytes
        self.quota_bytes = quota_bytes
        super().__init__("Upload would exceed the owner's storage quota")


class FolderUnavailableError(ValueError):
    pass


async def get_user_used_bytes(db: AsyncSession, user_id: UUID) -> int:
    file_bytes = await db.scalar(
        select(func.coalesce(func.sum(File.size_bytes), 0)).where(
            File.owner_id == user_id,
            ~exists().where(
                FileVersion.file_id == File.id,
            ),
            or_(
                and_(
                    File.status == "active",
                ),
                and_(
                    File.status == "pending",
                    File.upload_expires_at > func.now(),
                    ~exists().where(
                        MultipartUpload.file_id == File.id,
                        MultipartUpload.status == "pending",
                        MultipartUpload.expires_at > func.now(),
                    ),
                ),
            ),
        )
    )
    multipart_bytes = await db.scalar(
        select(func.coalesce(func.sum(MultipartUpload.declared_size_bytes), 0)).where(
            MultipartUpload.owner_id == user_id,
            MultipartUpload.status == "pending",
            MultipartUpload.expires_at > func.now(),
        )
    )
    version_bytes = await db.scalar(
        select(func.coalesce(func.sum(FileVersion.size_bytes), 0))
        .join(
            File,
            File.id == FileVersion.file_id,
        )
        .where(
            File.owner_id == user_id,
        )
    )
    return int((file_bytes or 0) + (multipart_bytes or 0) + (version_bytes or 0))


async def reserve_quota_and_create_pending_file(
    db: AsyncSession,
    uploader_id: UUID,
    filename: str,
    mime_type: str,
    size_bytes: int,
    folder_id: UUID | None = None,
) -> File:
    settings = get_settings()
    if size_bytes <= 0 or size_bytes > settings.max_file_size_bytes:
        raise FileSizeLimitError(settings.max_file_size_bytes)

    owner_id = uploader_id
    if folder_id is not None:
        folder = await db.scalar(
            select(Folder)
            .where(Folder.id == folder_id, Folder.deleted_at.is_(None))
            .with_for_update()
        )
        if folder is None:
            raise FolderUnavailableError("Folder does not exist")
        role = await get_folder_role(db, uploader_id, folder.id)
        if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
            raise FolderPermissionDeniedError("Folder is not available for upload")
        owner_id = folder.owner_id

    owner = await db.scalar(select(User).where(User.id == owner_id).with_for_update())
    if owner is None:
        raise FolderUnavailableError("Storage owner does not exist")

    used_bytes = await get_user_used_bytes(db, owner_id)
    if used_bytes + size_bytes > owner.quota_limit_bytes:
        raise QuotaExceededError(used_bytes, size_bytes, owner.quota_limit_bytes)

    file_id = uuid4()
    now = datetime.now(UTC)
    file = File(
        id=file_id,
        owner_id=owner_id,
        folder_id=folder_id,
        name=filename,
        mime_type=mime_type,
        size_bytes=size_bytes,
        storage_key=f"users/{owner_id}/{file_id}",
        status="pending",
        upload_expires_at=now + timedelta(minutes=UPLOAD_RESERVATION_MINUTES),
    )
    db.add(file)
    await db.flush()
    await db.commit()
    return file
