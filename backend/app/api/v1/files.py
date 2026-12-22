from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.integrations.storage import StorageClient, StorageError, get_storage_client
from app.schemas.file import (
    CompleteUploadResponse,
    FileAccessResponse,
    FileInitRequest,
    FileMetadataResponse,
    FilePreviewResponse,
    FileUpdateRequest,
    UploadInitResponse,
)
from app.services.file_service import (
    FileNotFoundError,
    UploadedObjectMissingError,
    UploadedObjectSizeMismatchError,
    UploadExpiredError,
    complete_upload,
    get_active_file,
    get_file_access_url,
    init_upload,
    update_file_metadata,
)
from app.services.permission_service import FolderPermissionDeniedError
from app.services.quota_service import (
    FileSizeLimitError,
    FolderUnavailableError,
    QuotaExceededError,
)
from app.services.trash_service import (
    TrashItemNotFoundError,
)
from app.services.trash_service import (
    trash_file as trash_file_service,
)

router = APIRouter(prefix="/files", tags=["files"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]
StorageDependency = Annotated[StorageClient, Depends(get_storage_client)]


@router.post("/init-upload", response_model=UploadInitResponse, status_code=201)
async def init_file_upload(
    payload: FileInitRequest,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> UploadInitResponse:
    try:
        result = await init_upload(
            db,
            storage,
            user,
            payload.filename,
            payload.mime_type,
            payload.size_bytes,
            payload.folder_id,
        )
    except FileSizeLimitError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": "file_too_large",
                "maximum_bytes": error.maximum_bytes,
            },
        ) from error
    except QuotaExceededError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "code": "quota_exceeded",
                "used_bytes": error.used_bytes,
                "requested_bytes": error.requested_bytes,
                "quota_bytes": error.quota_bytes,
            },
        ) from error
    except FolderUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create an upload URL",
        ) from error

    return UploadInitResponse(
        file=FileMetadataResponse.model_validate(result.file),
        upload_url=result.upload_url,
        expires_at=result.expires_at,
    )


@router.post("/{file_id}/complete-upload", response_model=CompleteUploadResponse)
async def complete_file_upload(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> CompleteUploadResponse:
    try:
        file = await complete_upload(db, storage, user, file_id)
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except UploadExpiredError as error:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=str(error)) from error
    except UploadedObjectMissingError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except UploadedObjectSizeMismatchError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not verify the uploaded object",
        ) from error
    return CompleteUploadResponse(file=FileMetadataResponse.model_validate(file))


@router.get("/{file_id}", response_model=FileMetadataResponse)
async def get_file_metadata(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> FileMetadataResponse:
    try:
        file = await get_active_file(db, user, file_id)
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return FileMetadataResponse.model_validate(file)


@router.get("/{file_id}/download", response_model=FileAccessResponse)
async def download_file(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> FileAccessResponse:
    try:
        access = await get_file_access_url(db, storage, user, file_id)
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create a download URL",
        ) from error
    return FileAccessResponse(url=access.url, expires_in=access.expires_in)


@router.get("/{file_id}/preview", response_model=FilePreviewResponse)
async def preview_file(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> FilePreviewResponse:
    try:
        access = await get_file_access_url(db, storage, user, file_id, inline=True)
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create a preview URL",
        ) from error
    return FilePreviewResponse(
        url=access.url,
        expires_in=access.expires_in,
        previewable=access.previewable,
    )


@router.patch("/{file_id}", response_model=FileMetadataResponse)
async def patch_file_metadata(
    file_id: UUID,
    payload: FileUpdateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> FileMetadataResponse:
    try:
        file = await update_file_metadata(
            db,
            user,
            file_id,
            name=payload.name,
            is_starred=payload.is_starred,
            folder_id=payload.folder_id,
            move_requested="folder_id" in payload.model_fields_set,
        )
    except FileNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return FileMetadataResponse.model_validate(file)


@router.delete("/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file_to_trash(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> Response:
    try:
        await trash_file_service(db, user, file_id)
    except TrashItemNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
