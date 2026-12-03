from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.integrations.storage import StorageClient, StorageError, get_storage_client
from app.schemas.file import FileMetadataResponse
from app.schemas.folder import (
    FolderMetadataResponse,
    TrashContentsResponse,
    TrashDeleteResponse,
)
from app.services.trash_service import (
    ActiveUploadReservationError,
    TrashDeleteResult,
    TrashItemNotFoundError,
    empty_trash,
    list_trash,
    permanently_delete_file,
    permanently_delete_folder,
    restore_file,
    restore_folder,
)

router = APIRouter(prefix="/trash", tags=["trash"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]
StorageDependency = Annotated[StorageClient, Depends(get_storage_client)]


def _delete_response(result: TrashDeleteResult) -> TrashDeleteResponse:
    return TrashDeleteResponse(
        deleted_files=result.deleted_files,
        deleted_folders=result.deleted_folders,
    )


@router.get("", response_model=TrashContentsResponse)
async def get_trash(
    user: CurrentUser,
    db: DatabaseSession,
) -> TrashContentsResponse:
    contents = await list_trash(db, user)
    return TrashContentsResponse(
        folders=[FolderMetadataResponse.model_validate(folder) for folder in contents.folders],
        files=[FileMetadataResponse.model_validate(file) for file in contents.files],
    )


@router.post("/files/{file_id}/restore", response_model=FileMetadataResponse)
async def restore_file_route(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> FileMetadataResponse:
    try:
        file = await restore_file(db, user, file_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return FileMetadataResponse.model_validate(file)


@router.post("/folders/{folder_id}/restore", response_model=FolderMetadataResponse)
async def restore_folder_route(
    folder_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> FolderMetadataResponse:
    try:
        folder = await restore_folder(db, user, folder_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return FolderMetadataResponse.model_validate(folder)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def permanently_delete_file_route(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> Response:
    try:
        await permanently_delete_file(db, storage, user, file_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ActiveUploadReservationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not permanently delete the file",
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/folders/{folder_id}", response_model=TrashDeleteResponse)
async def permanently_delete_folder_route(
    folder_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> TrashDeleteResponse:
    try:
        result = await permanently_delete_folder(db, storage, user, folder_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ActiveUploadReservationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not permanently delete the folder contents",
        ) from error
    return _delete_response(result)


@router.delete("", response_model=TrashDeleteResponse)
async def empty_trash_route(
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> TrashDeleteResponse:
    try:
        result = await empty_trash(db, storage, user)
    except ActiveUploadReservationError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not empty the trash",
        ) from error
    return _delete_response(result)
