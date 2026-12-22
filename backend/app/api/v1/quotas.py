from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.quota import QuotaSummaryResponse, QuotaUpdateRequest
from app.services.quota_admin_service import (
    QuotaPermissionDeniedError,
    QuotaUpdateError,
    QuotaUserNotFoundError,
    get_quota_summary,
    update_quota,
)

router = APIRouter(prefix="/quotas", tags=["quotas"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("/me", response_model=QuotaSummaryResponse)
async def get_my_quota(
    user: CurrentUser,
    db: DatabaseSession,
) -> QuotaSummaryResponse:
    try:
        summary = await get_quota_summary(db, user, user.id)
    except QuotaUserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return QuotaSummaryResponse.model_validate(summary)


@router.patch("/me", response_model=QuotaSummaryResponse)
async def update_my_quota(
    payload: QuotaUpdateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> QuotaSummaryResponse:
    try:
        summary = await update_quota(db, user, user.id, payload.quota_limit_bytes)
    except QuotaUserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except QuotaPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except QuotaUpdateError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return QuotaSummaryResponse.model_validate(summary)


@router.get("/{user_id}", response_model=QuotaSummaryResponse)
async def get_user_quota(
    user_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> QuotaSummaryResponse:
    try:
        summary = await get_quota_summary(db, user, user_id)
    except QuotaPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except QuotaUserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return QuotaSummaryResponse.model_validate(summary)


@router.patch("/{user_id}", response_model=QuotaSummaryResponse)
async def update_user_quota(
    user_id: UUID,
    payload: QuotaUpdateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> QuotaSummaryResponse:
    try:
        summary = await update_quota(db, user, user_id, payload.quota_limit_bytes)
    except QuotaPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except QuotaUserNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except QuotaUpdateError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return QuotaSummaryResponse.model_validate(summary)
