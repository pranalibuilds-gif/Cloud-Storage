from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    String,
    and_,
    func,
    literal,
    not_,
    or_,
    select,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Uuid

from app.models.file import File
from app.models.folder import Folder
from app.models.share import Share
from app.schemas.search import SearchCategory, SearchSortField, SortOrder

_DOCUMENT_MIME_TYPES = (
    "application/msword",
    "application/rtf",
    "application/vnd.oasis.opendocument.text",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
)


@dataclass(frozen=True)
class SearchResults:
    items: list[dict]
    total: int


def _accessible_folders_cte(user_id: UUID):
    shared_roots = (
        select(Folder.id.label("id"))
        .join(
            Share,
            and_(
                Share.resource_type == "folder",
                Share.resource_id == Folder.id,
            ),
        )
        .where(
            Share.shared_with_id == user_id,
            Folder.deleted_at.is_(None),
        )
        .cte("shared_folder_roots", recursive=True)
    )
    return shared_roots.union(
        select(Folder.id.label("id"))
        .join(shared_roots, Folder.parent_id == shared_roots.c.id)
        .where(Folder.deleted_at.is_(None))
    )


def _escaped_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _category_filter(category: SearchCategory):
    mime = func.lower(File.mime_type)
    if category == "image":
        return mime.like("image/%")
    if category == "pdf":
        return mime == "application/pdf"
    if category == "video":
        return mime.like("video/%")
    if category == "audio":
        return mime.like("audio/%")
    document = or_(
        mime.like("text/%"),
        mime.in_(_DOCUMENT_MIME_TYPES),
    )
    if category == "document":
        return document
    known = or_(
        mime.like("image/%"),
        mime == "application/pdf",
        mime.like("video/%"),
        mime.like("audio/%"),
        document,
    )
    return not_(known)


async def search_resources(
    db: AsyncSession,
    user_id: UUID,
    *,
    query: str | None = None,
    category: SearchCategory | None = None,
    starred_only: bool = False,
    sort_by: SearchSortField = "name",
    sort_order: SortOrder = "asc",
    limit: int = 50,
    offset: int = 0,
) -> SearchResults:
    shared_folders = _accessible_folders_cte(user_id)
    active_folder_ids = select(shared_folders.c.id)
    direct_file_shares = select(Share.resource_id).where(
        Share.shared_with_id == user_id,
        Share.resource_type == "file",
    )
    folder_access = or_(
        Folder.owner_id == user_id,
        Folder.id.in_(active_folder_ids),
    )
    file_access = or_(
        File.owner_id == user_id,
        File.id.in_(direct_file_shares),
        File.folder_id.in_(active_folder_ids),
    )

    folders_query = select(
        literal("folder", type_=String).label("resource_type"),
        Folder.id.label("id"),
        Folder.name.label("name"),
        Folder.owner_id.label("owner_id"),
        Folder.updated_at.label("updated_at"),
        Folder.is_starred.label("is_starred"),
        literal(None, type_=String).label("mime_type"),
        literal(None, type_=BigInteger).label("size_bytes"),
        Folder.parent_id.label("parent_id"),
        literal(None, type_=Uuid(as_uuid=True)).label("folder_id"),
    ).where(Folder.deleted_at.is_(None), folder_access)

    files_query = select(
        literal("file", type_=String).label("resource_type"),
        File.id.label("id"),
        File.name.label("name"),
        File.owner_id.label("owner_id"),
        File.updated_at.label("updated_at"),
        File.is_starred.label("is_starred"),
        File.mime_type.label("mime_type"),
        File.size_bytes.label("size_bytes"),
        literal(None, type_=Uuid(as_uuid=True)).label("parent_id"),
        File.folder_id.label("folder_id"),
    ).where(
        File.status == "active",
        File.deleted_at.is_(None),
        file_access,
    )
    if query and query.strip():
        pattern = _escaped_pattern(query.strip())
        folders_query = folders_query.where(Folder.name.ilike(pattern, escape="\\"))
        files_query = files_query.where(File.name.ilike(pattern, escape="\\"))
    if starred_only:
        folders_query = folders_query.where(Folder.is_starred.is_(True))
        files_query = files_query.where(File.is_starred.is_(True))
    if category is not None:
        files_query = files_query.where(_category_filter(category))
        resources = files_query.subquery("search_resources")
    else:
        resources = union_all(folders_query, files_query).subquery("search_resources")

    total = int(await db.scalar(select(func.count()).select_from(resources)) or 0)
    sort_column = getattr(resources.c, sort_by)
    ordering = sort_column.asc() if sort_order == "asc" else sort_column.desc()
    if sort_by == "size_bytes":
        ordering = ordering.nulls_last()
    rows = await db.execute(
        select(resources)
        .order_by(ordering, resources.c.resource_type, resources.c.id)
        .limit(limit)
        .offset(offset)
    )
    return SearchResults([dict(row) for row in rows.mappings()], total)
