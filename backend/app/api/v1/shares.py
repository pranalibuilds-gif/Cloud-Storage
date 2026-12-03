from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.share import (
    ShareCreateRequest,
    SharedResourceResponse,
    SharedWithMeResponse,
    ShareListResponse,
    ShareResponse,
)
from app.services.share_service import (
    SelfShareError,
    ShareNotFoundError,
    ShareOwnerOnlyError,
    ShareTargetNotFoundError,
    create_or_update_share,
    list_resource_shares,
    list_shared_with_me,
    revoke_share,
)

router = APIRouter(prefix="/shares", tags=["sharing"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


def _share_response(share, email: str) -> ShareResponse:
    return ShareResponse(
        id=share.id,
        resource_type=share.resource_type,
        resource_id=share.resource_id,
        shared_with_id=share.shared_with_id,
        shared_with_email=email,
        role=share.role,
        created_at=share.created_at,
    )


@router.post("", response_model=ShareResponse, status_code=status.HTTP_201_CREATED)
async def create_share(
    payload: ShareCreateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> ShareResponse:
    try:
        share, email = await create_or_update_share(
            db,
            user,
            payload.resource_type,
            payload.resource_id,
            str(payload.target_email),
            payload.role,
        )
    except ShareNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ShareOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except ShareTargetNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except SelfShareError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    return _share_response(share, email)


@router.get("", response_model=ShareListResponse)
async def get_resource_shares(
    resource_type: str,
    resource_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> ShareListResponse:
    if resource_type not in {"file", "folder"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT)
    try:
        shares = await list_resource_shares(
            db,
            user,
            resource_type,
            resource_id,
        )
    except ShareNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ShareOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return ShareListResponse(items=[_share_response(share, email) for share, email in shares])


@router.get("/shared-with-me", response_model=SharedWithMeResponse)
async def get_shared_with_me(
    user: CurrentUser,
    db: DatabaseSession,
) -> SharedWithMeResponse:
    resources = await list_shared_with_me(db, user)
    return SharedWithMeResponse(
        items=[SharedResourceResponse.model_validate(resource) for resource in resources]
    )


@router.delete("/{share_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_share(
    share_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> Response:
    try:
        await revoke_share(db, user, share_id)
    except ShareNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ShareOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
