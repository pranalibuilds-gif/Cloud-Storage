from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import (
    AccessRole,
    PermissionDeniedError,
    get_file_role,
    get_folder_role,
)
from app.models.file import File
from app.models.folder import Folder


class FolderPermissionDeniedError(PermissionDeniedError):
    pass


async def require_file_access(
    db: AsyncSession,
    file: File,
    user_id: UUID,
    *,
    write: bool = False,
) -> None:
    role = await get_file_role(db, user_id, file.id)
    if role is None or (write and role == AccessRole.VIEWER):
        action = "write" if write else "read"
        raise FolderPermissionDeniedError(f"File is not available for {action}")


async def require_folder_access(
    db: AsyncSession,
    folder: Folder,
    user_id: UUID,
    *,
    write: bool = False,
) -> None:
    role = await get_folder_role(db, user_id, folder.id)
    if role is None or (write and role == AccessRole.VIEWER):
        action = "write" if write else "read"
        raise FolderPermissionDeniedError(f"Folder is not available for {action}")
