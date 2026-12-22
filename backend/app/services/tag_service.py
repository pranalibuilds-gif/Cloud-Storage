from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import AccessRole, get_file_role
from app.models.file import File
from app.models.file_tag import FileTag
from app.models.tag import Tag
from app.models.user import User
from app.services.activity_service import record_activity


class TagNotFoundError(LookupError):
    pass


class TagPermissionDeniedError(PermissionError):
    pass


class TagConflictError(ValueError):
    pass


async def _visible_file_ids(db: AsyncSession, user_id: UUID) -> list[UUID]:
    files = list(
        await db.scalars(select(File).where(File.status == "active", File.deleted_at.is_(None)))
    )
    visible: list[UUID] = []
    for file in files:
        role = await get_file_role(db, user_id, file.id)
        if role is not None:
            visible.append(file.id)
    return visible


async def list_tags(db: AsyncSession, user: User, search: str | None = None) -> list[Tag]:
    visible_ids = await _visible_file_ids(db, user.id)
    query = select(Tag).where(
        (Tag.owner_id == user.id)
        | Tag.id.in_(select(FileTag.tag_id).where(FileTag.file_id.in_(visible_ids)))
    )
    if search:
        query = query.where(Tag.name.ilike(f"%{search.strip()}%"))
    return list(await db.scalars(query.order_by(Tag.name)))


async def create_tag(db: AsyncSession, user: User, name: str) -> Tag:
    async with db.begin():
        tag = Tag(owner_id=user.id, name=name, created_by_id=user.id)
        db.add(tag)
        try:
            await db.flush()
            await db.refresh(tag)
        except IntegrityError as error:
            raise TagConflictError("A tag with this name already exists") from error
    return tag


async def update_tag(db: AsyncSession, user: User, tag_id: UUID, name: str) -> Tag:
    async with db.begin():
        tag = await db.scalar(select(Tag).where(Tag.id == tag_id).with_for_update())
        if tag is None:
            raise TagNotFoundError("Tag not found")
        if tag.owner_id != user.id:
            raise TagPermissionDeniedError("Only the workspace owner can update tags")
        tag.name = name
        try:
            await db.flush()
            await db.refresh(tag)
        except IntegrityError as error:
            raise TagConflictError("A tag with this name already exists") from error
    return tag


async def delete_tag(db: AsyncSession, user: User, tag_id: UUID) -> None:
    async with db.begin():
        tag = await db.scalar(select(Tag).where(Tag.id == tag_id).with_for_update())
        if tag is None:
            raise TagNotFoundError("Tag not found")
        if tag.owner_id != user.id:
            raise TagPermissionDeniedError("Only the workspace owner can delete tags")
        await db.delete(tag)


async def attach_tag(db: AsyncSession, user: User, file_id: UUID, tag_id: UUID) -> FileTag:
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
            raise TagNotFoundError("File not found")
        role = await get_file_role(db, user.id, file_id)
        if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
            raise TagPermissionDeniedError("A Viewer cannot attach tags")

        tag = await db.scalar(select(Tag).where(Tag.id == tag_id).with_for_update())
        if tag is None:
            raise TagNotFoundError("Tag not found")
        if tag.owner_id != file.owner_id:
            raise TagPermissionDeniedError("Tag is outside the file workspace")

        existing = await db.scalar(
            select(FileTag).where(FileTag.file_id == file_id, FileTag.tag_id == tag_id)
        )
        if existing is not None:
            return existing
        link = FileTag(file_id=file_id, tag_id=tag_id, created_by_id=user.id)
        db.add(link)
        try:
            await db.flush()
            await db.refresh(link)
        except IntegrityError as error:
            raise TagConflictError("Tag is already attached to this file") from error
        await record_activity(
            db,
            owner_id=file.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="tag.attach",
            resource_type="file",
            resource_id=file.id,
            metadata={"tag_id": str(tag_id)},
        )
    return link


async def detach_tag(db: AsyncSession, user: User, file_id: UUID, tag_id: UUID) -> None:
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
            raise TagNotFoundError("File not found")
        role = await get_file_role(db, user.id, file_id)
        if role not in {AccessRole.OWNER, AccessRole.EDITOR}:
            raise TagPermissionDeniedError("A Viewer cannot detach tags")
        link = await db.scalar(
            select(FileTag).where(FileTag.file_id == file_id, FileTag.tag_id == tag_id)
        )
        if link is None:
            raise TagNotFoundError("Tag attachment not found")
        await db.delete(link)
        await record_activity(
            db,
            owner_id=file.owner_id,
            actor_type="user",
            actor_id=user.id,
            action="tag.detach",
            resource_type="file",
            resource_id=file.id,
            metadata={"tag_id": str(tag_id)},
        )


async def filter_files_by_tags(
    db: AsyncSession,
    user: User,
    tag_ids: list[UUID],
) -> list[File]:
    if not tag_ids:
        return []
    visible_ids = await _visible_file_ids(db, user.id)
    rows = list(
        await db.scalars(
            select(File)
            .join(FileTag, FileTag.file_id == File.id)
            .where(
                File.id.in_(visible_ids),
                File.status == "active",
                File.deleted_at.is_(None),
                FileTag.tag_id.in_(tag_ids),
            )
            .distinct()
        )
    )
    return rows
