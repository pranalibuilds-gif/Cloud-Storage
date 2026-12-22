import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.recursive import folder_subtree_cte
from app.core.security import hash_password
from app.integrations.storage import (
    PREVIEWABLE_MIME_TYPES,
    StorageClient,
)
from app.models.file import File
from app.models.folder import Folder
from app.models.link_share import LinkShare
from app.models.user import User
from app.services.activity_service import record_activity, record_public_visitor_activity
from app.services.folder_service import FolderContents, get_breadcrumbs

ResourceType = Literal["file", "folder"]


class PublicLinkNotFoundError(LookupError):
    pass


class PublicLinkOwnerOnlyError(PermissionError):
    pass


class PublicPasswordRequiredError(PermissionError):
    pass


@dataclass(frozen=True)
class CreatedPublicLink:
    link: LinkShare
    token: str
    resource_name: str


@dataclass(frozen=True)
class PublicFileAccess:
    url: str
    expires_in: int
    previewable: bool


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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
        raise PublicLinkNotFoundError("Active resource not found")
    if resource.owner_id != owner_id:
        raise PublicLinkOwnerOnlyError("Only the resource owner can manage public links")
    return resource


async def create_public_link(
    db: AsyncSession,
    owner: User,
    resource_type: ResourceType,
    resource_id: UUID,
    password: str | None,
    expires_at: datetime | None,
) -> CreatedPublicLink:
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise ValueError("Expiration timestamp must be in the future")
    token = secrets.token_urlsafe(32)
    async with db.begin():
        resource = await _owned_active_resource(
            db,
            owner.id,
            resource_type,
            resource_id,
        )
        link = LinkShare(
            token_hash=_token_hash(token),
            resource_type=resource_type,
            resource_id=resource_id,
            password_hash=hash_password(password) if password is not None else None,
            expires_at=expires_at,
            created_by_id=owner.id,
        )
        db.add(link)
        await db.flush()
        await db.refresh(link)
        await record_activity(
            db,
            owner_id=owner.id,
            actor_type="user",
            actor_id=owner.id,
            action="public_link.create",
            resource_type=resource_type,
            resource_id=resource_id,
        )
    return CreatedPublicLink(link, token, resource.name)


async def list_public_links(
    db: AsyncSession,
    owner: User,
    resource_type: ResourceType,
    resource_id: UUID,
) -> list[tuple[LinkShare, str]]:
    async with db.begin():
        resource = await _owned_active_resource(
            db,
            owner.id,
            resource_type,
            resource_id,
        )
        links = list(
            await db.scalars(
                select(LinkShare)
                .where(
                    LinkShare.resource_type == resource_type,
                    LinkShare.resource_id == resource_id,
                    LinkShare.revoked_at.is_(None),
                    or_(
                        LinkShare.expires_at.is_(None),
                        LinkShare.expires_at > datetime.now(UTC),
                    ),
                )
                .order_by(LinkShare.created_at.desc())
            )
        )
        return [(link, resource.name) for link in links]


async def revoke_public_link(
    db: AsyncSession,
    owner: User,
    link_id: UUID,
) -> None:
    async with db.begin():
        link = await db.scalar(select(LinkShare).where(LinkShare.id == link_id).with_for_update())
        if link is None or link.revoked_at is not None:
            raise PublicLinkNotFoundError("Public link not found")
        try:
            await _owned_active_resource(
                db,
                owner.id,
                link.resource_type,
                link.resource_id,
            )
        except PublicLinkNotFoundError as error:
            raise PublicLinkOwnerOnlyError(
                "Only the resource owner can revoke public links"
            ) from error
        link.revoked_at = datetime.now(UTC)
        await record_activity(
            db,
            owner_id=owner.id,
            actor_type="user",
            actor_id=owner.id,
            action="public_link.revoke",
            resource_type=link.resource_type,
            resource_id=link.resource_id,
        )


async def get_active_public_link(
    db: AsyncSession,
    token: str,
) -> tuple[LinkShare, File | Folder]:
    link = await db.scalar(select(LinkShare).where(LinkShare.token_hash == _token_hash(token)))
    now = datetime.now(UTC)
    if (
        link is None
        or link.revoked_at is not None
        or (link.expires_at is not None and link.expires_at <= now)
    ):
        raise PublicLinkNotFoundError("Public link not found or no longer active")

    try:
        resource = await _owned_active_resource(
            db,
            link.created_by_id,
            link.resource_type,
            link.resource_id,
        )
    except (PublicLinkNotFoundError, PublicLinkOwnerOnlyError) as error:
        raise PublicLinkNotFoundError("Public link resource is no longer available") from error
    return link, resource


async def get_public_folder_contents(
    db: AsyncSession,
    link: LinkShare,
    requested_folder_id: UUID,
) -> FolderContents:
    if link.resource_type != "folder":
        raise PublicLinkNotFoundError("This public link does not grant folder access")
    root = await db.scalar(
        select(Folder).where(
            Folder.id == link.resource_id,
            Folder.deleted_at.is_(None),
        )
    )
    folder = await db.scalar(
        select(Folder).where(
            Folder.id == requested_folder_id,
            Folder.owner_id == link.created_by_id,
            Folder.deleted_at.is_(None),
        )
    )
    if root is None or folder is None:
        raise PublicLinkNotFoundError("Folder is not available through this public link")

    subtree = folder_subtree_cte(root.id)
    contained_id = await db.scalar(select(subtree.c.id).where(subtree.c.id == folder.id).limit(1))
    if contained_id is None:
        raise PublicLinkNotFoundError("Folder is outside this public link")

    breadcrumbs = await get_breadcrumbs(db, folder.id)
    root_index = next(
        (index for index, breadcrumb in enumerate(breadcrumbs) if breadcrumb.id == root.id),
        None,
    )
    if root_index is None:
        raise PublicLinkNotFoundError("Folder is outside this public link")
    breadcrumbs = breadcrumbs[root_index:]
    folders = list(
        await db.scalars(
            select(Folder)
            .where(
                Folder.owner_id == root.owner_id,
                Folder.parent_id == folder.id,
                Folder.deleted_at.is_(None),
            )
            .order_by(Folder.name, Folder.id)
        )
    )
    files = list(
        await db.scalars(
            select(File)
            .where(
                File.owner_id == root.owner_id,
                File.folder_id == folder.id,
                File.status == "active",
                File.deleted_at.is_(None),
            )
            .order_by(File.name, File.id)
        )
    )
    return FolderContents(folder, breadcrumbs, folders, files)


async def get_public_file_access(
    db: AsyncSession,
    storage: StorageClient,
    link: LinkShare,
    file_id: UUID,
    *,
    inline: bool = False,
) -> PublicFileAccess:
    file = await db.scalar(
        select(File).where(
            File.id == file_id,
            File.status == "active",
            File.deleted_at.is_(None),
        )
    )
    if file is None:
        raise PublicLinkNotFoundError("File is not available through this public link")
    if link.resource_type == "file":
        contained = file.id == link.resource_id
    else:
        root = await db.scalar(
            select(Folder).where(
                Folder.id == link.resource_id,
                Folder.deleted_at.is_(None),
            )
        )
        if root is None or file.owner_id != root.owner_id or file.folder_id is None:
            contained = False
        else:
            subtree = folder_subtree_cte(root.id)
            active_folder_ids = (
                select(Folder.id)
                .join(subtree, Folder.id == subtree.c.id)
                .where(Folder.deleted_at.is_(None))
            )
            contained = (
                await db.scalar(
                    select(Folder.id)
                    .where(
                        Folder.id == file.folder_id,
                        Folder.id.in_(active_folder_ids),
                    )
                    .limit(1)
                )
            ) is not None
    if not contained or file.owner_id != link.created_by_id:
        raise PublicLinkNotFoundError("File is outside this public link")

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
    await record_public_visitor_activity(
        db,
        owner_id=file.owner_id,
        action="public_link.download",
        resource_type="file",
        resource_id=file.id,
    )
    await db.commit()
    return PublicFileAccess(url, expires_in, previewable)
