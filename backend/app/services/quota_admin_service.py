from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.services.activity_service import record_activity
from app.services.quota_service import (
    MAX_QUOTA_BYTES,
    get_user_used_bytes,
)


class QuotaUserNotFoundError(LookupError):
    pass


class QuotaPermissionDeniedError(PermissionError):
    pass


class QuotaUpdateError(ValueError):
    pass


async def get_quota_summary(db: AsyncSession, user: User, target_user_id: UUID) -> dict:
    if target_user_id != user.id:
        raise QuotaPermissionDeniedError("Users may inspect only their own quota")
    target = await db.scalar(select(User).where(User.id == target_user_id))
    if target is None:
        raise QuotaUserNotFoundError("User not found")
    used = await get_user_used_bytes(db, target.id)
    limit = target.quota_limit_bytes
    if limit < 1_073_741_824:
        tier = "starter"
    elif limit < 10_737_418_240:
        tier = "standard"
    else:
        tier = "large"
    return {
        "user_id": target.id,
        "used_bytes": used,
        "quota_limit_bytes": limit,
        "available_bytes": max(limit - used, 0),
        "tier": tier,
    }


async def update_quota(
    db: AsyncSession,
    user: User,
    target_user_id: UUID,
    quota_limit_bytes: int,
) -> dict:
    if target_user_id != user.id:
        raise QuotaPermissionDeniedError("Users may adjust only their own quota")
    if quota_limit_bytes > MAX_QUOTA_BYTES:
        raise QuotaUpdateError(f"Quota limit cannot exceed {MAX_QUOTA_BYTES} bytes")
    async with db.begin():
        target = await db.scalar(select(User).where(User.id == target_user_id).with_for_update())
        if target is None:
            raise QuotaUserNotFoundError("User not found")
        used = await get_user_used_bytes(db, target.id)
        if quota_limit_bytes < used:
            raise QuotaUpdateError(f"Quota limit cannot be below current usage of {used} bytes")
        target.quota_limit_bytes = quota_limit_bytes
        await db.flush()
        await db.refresh(target)
        await record_activity(
            db,
            owner_id=target.id,
            actor_type="user",
            actor_id=user.id,
            action="quota.update",
            resource_type="user",
            resource_id=target.id,
            metadata={"size_bytes": quota_limit_bytes},
        )
    return await get_quota_summary(db, user, target.id)
