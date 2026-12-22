from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.activity import ActivityResponse
from app.services.activity_service import list_activities

router = APIRouter(prefix="/activities", tags=["activities"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=list[ActivityResponse])
async def get_activities(
    user: CurrentUser,
    db: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    action: str | None = None,
    resource_type: str | None = None,
) -> list[ActivityResponse]:
    activities = await list_activities(
        db,
        user,
        limit=limit,
        offset=offset,
        action=action,
        resource_type=resource_type,
    )
    return [ActivityResponse.model_validate(activity) for activity in activities]
