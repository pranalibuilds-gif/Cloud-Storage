from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.file import File
from app.models.folder import Folder
from app.models.share import Share
from app.models.user import User
from app.services.activity_service import record_activity

ResourceType = Literal["file", "folder"]
ShareRole = Literal["viewer", "editor"]


class ShareNotFoundError(LookupError):
    pass


class ShareOwnerOnlyError(PermissionError):
    pass


class ShareTargetNotFoundError(LookupError):
    pass


class SelfShareError(ValueError):
    pass


@dataclass(frozen=True)
class SharedResource:
    resource_type: ResourceType
    resource_id: UUID
    name: str
    role: ShareRole
    owner_id: UUID
    owner_email: str
    parent_id: UUID | None = None
    folder_id: UUID | None = None
    mime_type: str | None = None
    size_bytes: int | None = None


async def _owned_active_resource(
    db: AsyncSession,
    owner_id: UUID,
    resource_type: ResourceType,
    resource_id: UUID,
) -> File | Folder:
    if resource_type == "file":
        resource = await db.scalar(
            select(File).where(
                File.id == resource_id,
                File.status == "active",
                File.deleted_at.is_(None),
            )
        )
    else:
        resource = await db.scalar(
            select(Folder).where(
                Folder.id == resource_id,
                Folder.deleted_at.is_(None),
            )
        )
    if resource is None:
        raise ShareNotFoundError("Active resource not found")
    if resource.owner_id != owner_id:
        raise ShareOwnerOnlyError("Only the resource owner can manage shares")
    return resource


async def create_or_update_share(
    db: AsyncSession,
    owner: User,
    resource_type: ResourceType,
    resource_id: UUID,
    target_email: str,
    role: ShareRole,
) -> tuple[Share, str]:
    async with db.begin():
        await _owned_active_resource(db, owner.id, resource_type, resource_id)
        target = await db.scalar(
            select(User).where(func.lower(User.email) == target_email.strip().lower())
        )
        if target is None:
            raise ShareTargetNotFoundError("Share recipient does not exist")
        if target.id == owner.id:
            raise SelfShareError("You cannot share a resource with yourself")

        statement = (
            insert(Share)
            .values(
                resource_type=resource_type,
                resource_id=resource_id,
                shared_by_id=owner.id,
                shared_with_id=target.id,
                role=role,
            )
            .on_conflict_do_update(
                index_elements=[
                    Share.resource_type,
                    Share.resource_id,
                    Share.shared_with_id,
                ],
                set_={"role": role},
            )
            .returning(Share)
        )
        share = await db.scalar(statement)
        if share is None:
            raise RuntimeError("Share upsert did not return a share")
        await record_activity(
            db,
            owner_id=owner.id,
            actor_type="user",
            actor_id=owner.id,
            action="share.create",
            resource_type=resource_type,
            resource_id=resource_id,
            metadata={"role": role},
        )
    return share, target.email


async def list_resource_shares(
    db: AsyncSession,
    owner: User,
    resource_type: ResourceType,
    resource_id: UUID,
) -> list[tuple[Share, str]]:
    async with db.begin():
        await _owned_active_resource(db, owner.id, resource_type, resource_id)
        rows = await db.execute(
            select(Share, User.email)
            .join(User, User.id == Share.shared_with_id)
            .where(
                Share.resource_type == resource_type,
                Share.resource_id == resource_id,
            )
            .order_by(User.email)
        )
        return [(share, email) for share, email in rows]


async def revoke_share(db: AsyncSession, owner: User, share_id: UUID) -> None:
    async with db.begin():
        share = await db.scalar(select(Share).where(Share.id == share_id).with_for_update())
        if share is None:
            raise ShareNotFoundError("Share not found")
        try:
            await _owned_active_resource(
                db,
                owner.id,
                share.resource_type,
                share.resource_id,
            )
        except ShareNotFoundError as error:
            raise ShareOwnerOnlyError("Only the resource owner can revoke this share") from error
        await db.delete(share)
        await record_activity(
            db,
            owner_id=owner.id,
            actor_type="user",
            actor_id=owner.id,
            action="share.revoke",
            resource_type=share.resource_type,
            resource_id=share.resource_id,
        )


async def list_shared_with_me(db: AsyncSession, user: User) -> list[SharedResource]:
    folders = await db.execute(
        select(Share, Folder, User)
        .join(
            Folder,
            and_(
                Share.resource_type == "folder",
                Share.resource_id == Folder.id,
            ),
        )
        .join(User, User.id == Folder.owner_id)
        .where(
            Share.shared_with_id == user.id,
            Folder.deleted_at.is_(None),
        )
        .order_by(Folder.name, Folder.id)
    )
    shared_folders = [
        SharedResource(
            resource_type="folder",
            resource_id=folder.id,
            name=folder.name,
            role=share.role,
            owner_id=owner.id,
            owner_email=owner.email,
            parent_id=folder.parent_id,
        )
        for share, folder, owner in folders
    ]

    files = await db.execute(
        select(Share, File, User)
        .join(
            File,
            and_(
                Share.resource_type == "file",
                Share.resource_id == File.id,
            ),
        )
        .join(User, User.id == File.owner_id)
        .where(
            Share.shared_with_id == user.id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
        .order_by(File.name, File.id)
    )
    shared_files = [
        SharedResource(
            resource_type="file",
            resource_id=file.id,
            name=file.name,
            role=share.role,
            owner_id=owner.id,
            owner_email=owner.email,
            folder_id=file.folder_id,
            mime_type=file.mime_type,
            size_bytes=file.size_bytes,
        )
        for share, file, owner in files
    ]
    return shared_folders + shared_files
