from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import asc, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.recursive import folder_ancestors_cte
from app.models.file import File
from app.models.folder import Folder
from app.models.user import User
from app.services.permission_service import (
    FolderPermissionDeniedError,
    require_folder_access,
)


class FolderNotFoundError(LookupError):
    pass


class CircularFolderMoveError(ValueError):
    pass


@dataclass(frozen=True)
class FolderContents:
    folder: Folder | None
    breadcrumbs: list[Folder]
    folders: list[Folder]
    files: list[File]


async def _get_active_folder(
    db: AsyncSession,
    folder_id: UUID,
    *,
    for_update: bool = False,
) -> Folder:
    statement = select(Folder).where(Folder.id == folder_id, Folder.deleted_at.is_(None))
    if for_update:
        statement = statement.with_for_update()
    folder = await db.scalar(statement)
    if folder is None:
        raise FolderNotFoundError("Folder not found")
    return folder


async def create_folder(
    db: AsyncSession,
    user: User,
    name: str,
    parent_id: UUID | None = None,
) -> Folder:
    owner_id = user.id
    async with db.begin():
        if parent_id is not None:
            parent = await db.scalar(
                select(Folder)
                .where(Folder.id == parent_id, Folder.deleted_at.is_(None))
                .with_for_update()
            )
            if parent is None:
                raise FolderNotFoundError("Parent folder not found")
            await require_folder_access(db, parent, user.id, write=True)
            owner_id = parent.owner_id

        folder = Folder(
            id=uuid4(),
            owner_id=owner_id,
            parent_id=parent_id,
            name=name,
        )
        db.add(folder)
        await db.flush()
        await db.refresh(folder)
    return folder


async def get_breadcrumbs(db: AsyncSession, folder_id: UUID) -> list[Folder]:
    ancestors = folder_ancestors_cte(folder_id)
    rows = await db.execute(
        select(Folder, ancestors.c.parent_id).join(ancestors, Folder.id == ancestors.c.id)
    )
    folders_by_id: dict[UUID, Folder] = {}
    parents_by_id: dict[UUID, UUID | None] = {}
    for folder, parent_id in rows:
        folders_by_id[folder.id] = folder
        parents_by_id[folder.id] = parent_id

    ordered_ids: list[UUID] = []
    seen_ids: set[UUID] = set()
    current_id: UUID | None = folder_id
    while current_id is not None and current_id in parents_by_id and current_id not in seen_ids:
        ordered_ids.append(current_id)
        seen_ids.add(current_id)
        current_id = parents_by_id[current_id]
    return [folders_by_id[ancestor_id] for ancestor_id in reversed(ordered_ids)]


async def get_folder_contents(
    db: AsyncSession,
    user: User,
    folder_id: UUID | None,
    sort_by: Literal["name", "created_at", "updated_at"] = "name",
    sort_order: Literal["asc", "desc"] = "asc",
) -> FolderContents:
    folder: Folder | None = None
    breadcrumbs: list[Folder] = []
    owner_id = user.id
    if folder_id is not None:
        folder = await _get_active_folder(db, folder_id)
        await require_folder_access(db, folder, user.id)
        owner_id = folder.owner_id
        breadcrumbs = await get_breadcrumbs(db, folder.id)

    folder_column = getattr(Folder, sort_by)
    file_column = getattr(File, sort_by)
    ordering = asc if sort_order == "asc" else desc

    folders = list(
        await db.scalars(
            select(Folder)
            .where(
                Folder.owner_id == owner_id,
                Folder.parent_id == folder_id,
                Folder.deleted_at.is_(None),
            )
            .order_by(ordering(folder_column), Folder.id)
        )
    )
    files = list(
        await db.scalars(
            select(File)
            .where(
                File.owner_id == owner_id,
                File.folder_id == folder_id,
                File.status == "active",
                File.deleted_at.is_(None),
            )
            .order_by(ordering(file_column), File.id)
        )
    )
    return FolderContents(folder, breadcrumbs, folders, files)


async def update_folder(
    db: AsyncSession,
    user: User,
    folder_id: UUID,
    *,
    name: str | None = None,
    parent_id: UUID | None = None,
    move_requested: bool = False,
    is_starred: bool | None = None,
) -> Folder:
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
            raise FolderNotFoundError("Folder not found")
        await require_folder_access(db, folder, user.id, write=True)

        if move_requested and parent_id != folder.parent_id:
            if parent_id is not None:
                parent = await _get_active_folder(db, parent_id, for_update=True)
                await require_folder_access(db, parent, user.id, write=True)
                if parent.owner_id != folder.owner_id:
                    raise FolderPermissionDeniedError(
                        "Folders cannot be moved between different owners"
                    )
                ancestors = folder_ancestors_cte(parent.id)
                cycle = await db.scalar(
                    select(ancestors.c.id).where(ancestors.c.id == folder.id).limit(1)
                )
                if cycle is not None:
                    raise CircularFolderMoveError(
                        "A folder cannot be moved into itself or a descendant"
                    )
            folder.parent_id = parent_id

        if name is not None:
            folder.name = name
        if is_starred is not None:
            folder.is_starred = is_starred
        await db.flush()
        await db.refresh(folder)
    return folder
