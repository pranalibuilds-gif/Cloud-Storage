from collections.abc import Mapping
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import get_file_role, get_folder_role
from app.models.activity import Activity
from app.models.file import File
from app.models.folder import Folder
from app.models.user import User


def redact_metadata(metadata: Mapping[str, object] | None = None) -> dict[str, object]:
    allowed = {"name", "size_bytes", "mime_type", "role", "tag_id", "version_id"}
    return {
        str(key): value
        for key, value in (metadata or {}).items()
        if key in allowed and isinstance(value, (str, int, bool, float, type(None)))
    }


async def record_activity(
    db: AsyncSession,
    *,
    owner_id: UUID,
    actor_type: str,
    actor_id: UUID | None,
    action: str,
    resource_type: str,
    resource_id: UUID | None,
    metadata: Mapping[str, object] | None = None,
) -> Activity:
    activity = Activity(
        owner_id=owner_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata_json=redact_metadata(metadata),
    )
    db.add(activity)
    await db.flush()
    return activity


async def record_public_visitor_activity(
    db: AsyncSession,
    *,
    owner_id: UUID,
    action: str,
    resource_type: str,
    resource_id: UUID | None,
    metadata: Mapping[str, object] | None = None,
) -> Activity:
    return await record_activity(
        db,
        owner_id=owner_id,
        actor_type="public_visitor",
        actor_id=None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata,
    )


async def list_activities(
    db: AsyncSession,
    user: User,
    *,
    limit: int = 50,
    offset: int = 0,
    action: str | None = None,
    resource_type: str | None = None,
) -> list[Activity]:
    query = select(Activity).where(
        or_(
            Activity.owner_id == user.id,
            Activity.resource_id.in_(
                select(File.id).where(
                    File.owner_id != user.id,
                    File.status == "active",
                    File.deleted_at.is_(None),
                )
            ),
            Activity.resource_id.in_(
                select(Folder.id).where(
                    Folder.owner_id != user.id,
                    Folder.deleted_at.is_(None),
                )
            ),
        )
    )
    if action:
        query = query.where(Activity.action == action)
    if resource_type:
        query = query.where(Activity.resource_type == resource_type)

    candidates = list(
        await db.scalars(
            query.order_by(Activity.created_at.desc(), Activity.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    visible: list[Activity] = []
    for activity in candidates:
        if activity.owner_id == user.id:
            visible.append(activity)
            continue
        if activity.resource_type == "file":
            role = await get_file_role(db, user.id, activity.resource_id)
            if role is not None:
                visible.append(activity)
        elif activity.resource_type == "folder":
            role = await get_folder_role(db, user.id, activity.resource_id)
            if role is not None:
                visible.append(activity)
    return visible
