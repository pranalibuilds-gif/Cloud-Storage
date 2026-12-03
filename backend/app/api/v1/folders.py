from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.folder import (
    FolderCreateRequest,
    FolderListingResponse,
    FolderMetadataResponse,
    FolderSortField,
    FolderUpdateRequest,
    SortOrder,
)
from app.services.folder_service import (
    CircularFolderMoveError,
    FolderContents,
    FolderNotFoundError,
    create_folder,
    get_folder_contents,
    update_folder,
)
from app.services.permission_service import FolderPermissionDeniedError
from app.services.trash_service import (
    TrashItemNotFoundError,
    trash_folder,
)

router = APIRouter(prefix="/folders", tags=["folders"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


def _folder_listing_response(contents: FolderContents) -> FolderListingResponse:
    return FolderListingResponse(
        folder=(
            FolderMetadataResponse.model_validate(contents.folder)
            if contents.folder is not None
            else None
        ),
        breadcrumbs=[
            FolderMetadataResponse.model_validate(folder) for folder in contents.breadcrumbs
        ],
        folders=[FolderMetadataResponse.model_validate(folder) for folder in contents.folders],
        files=contents.files,
    )


@router.post("", response_model=FolderMetadataResponse, status_code=status.HTTP_201_CREATED)
async def create_folder_route(
    payload: FolderCreateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> FolderMetadataResponse:
    try:
        folder = await create_folder(db, user, payload.name, payload.parent_id)
    except FolderNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return FolderMetadataResponse.model_validate(folder)


@router.get("", response_model=FolderListingResponse)
async def get_root_contents(
    user: CurrentUser,
    db: DatabaseSession,
    sort_by: FolderSortField = "name",
    sort_order: SortOrder = "asc",
) -> FolderListingResponse:
    contents = await get_folder_contents(db, user, None, sort_by, sort_order)
    return _folder_listing_response(contents)


@router.get("/{folder_id}", response_model=FolderListingResponse)
async def get_folder_contents_route(
    folder_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    sort_by: FolderSortField = "name",
    sort_order: SortOrder = "asc",
) -> FolderListingResponse:
    try:
        contents = await get_folder_contents(db, user, folder_id, sort_by, sort_order)
    except FolderNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return _folder_listing_response(contents)


@router.patch("/{folder_id}", response_model=FolderMetadataResponse)
async def update_folder_route(
    folder_id: UUID,
    payload: FolderUpdateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> FolderMetadataResponse:
    try:
        folder = await update_folder(
            db,
            user,
            folder_id,
            name=payload.name,
            parent_id=payload.parent_id,
            move_requested="parent_id" in payload.model_fields_set,
            is_starred=payload.is_starred,
        )
    except FolderNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except CircularFolderMoveError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    return FolderMetadataResponse.model_validate(folder)


@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder_to_trash(
    folder_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> Response:
    try:
        await trash_folder(db, user, folder_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
