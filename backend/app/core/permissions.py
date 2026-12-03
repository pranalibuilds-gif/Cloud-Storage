from enum import StrEnum
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.recursive import folder_ancestors_cte
from app.models.file import File
from app.models.folder import Folder
from app.models.share import Share


class AccessRole(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


class PermissionDeniedError(PermissionError):
    pass


def _highest_role(roles: list[str]) -> AccessRole | None:
    if AccessRole.EDITOR in roles:
        return AccessRole.EDITOR
    if AccessRole.VIEWER in roles:
        return AccessRole.VIEWER
    return None


async def get_folder_role(
    db: AsyncSession,
    user_id: UUID,
    folder_id: UUID,
) -> AccessRole | None:
    folder = await db.scalar(
        select(Folder).where(Folder.id == folder_id, Folder.deleted_at.is_(None))
    )
    if folder is None:
        return None
    if folder.owner_id == user_id:
        return AccessRole.OWNER

    ancestors = folder_ancestors_cte(folder.id)
    active_folder_ids = (
        select(Folder.id)
        .join(ancestors, Folder.id == ancestors.c.id)
        .where(Folder.deleted_at.is_(None))
    )
    roles = list(
        await db.scalars(
            select(Share.role).where(
                Share.shared_with_id == user_id,
                Share.resource_type == "folder",
                Share.resource_id.in_(active_folder_ids),
            )
        )
    )
    return _highest_role(roles)


async def get_file_role(
    db: AsyncSession,
    user_id: UUID,
    file_id: UUID,
) -> AccessRole | None:
    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
    )
    if file is None:
        return None
    if file.owner_id == user_id:
        return AccessRole.OWNER

    role_filters = [
        and_(Share.resource_type == "file", Share.resource_id == file.id),
    ]
    if file.folder_id is not None:
        ancestors = folder_ancestors_cte(file.folder_id)
        active_folder_ids = (
            select(Folder.id)
            .join(ancestors, Folder.id == ancestors.c.id)
            .where(Folder.deleted_at.is_(None))
        )
        role_filters.append(
            and_(
                Share.resource_type == "folder",
                Share.resource_id.in_(active_folder_ids),
            )
        )

    roles = list(
        await db.scalars(
            select(Share.role).where(
                Share.shared_with_id == user_id,
                or_(*role_filters),
            )
        )
    )
    return _highest_role(roles)
