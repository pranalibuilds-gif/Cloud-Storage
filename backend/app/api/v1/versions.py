from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.integrations.storage import StorageClient, StorageError, get_storage_client
from app.schemas.file import FileMetadataResponse
from app.schemas.version import (
    FileVersionResponse,
    VersionAccessResponse,
    VersionInitRequest,
    VersionInitResponse,
)
from app.services.permission_service import FolderPermissionDeniedError
from app.services.quota_service import (
    FolderUnavailableError,
    QuotaExceededError,
)
from app.services.version_service import (
    VersionNotFoundError,
    VersionUploadExpiredError,
    VersionUploadMissingError,
    VersionUploadSizeMismatchError,
    complete_version_upload,
    get_version_access_url,
    init_version_upload,
    list_versions,
    restore_version,
)

router = APIRouter(prefix="/files/{file_id}/versions", tags=["file versions"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]
StorageDependency = Annotated[StorageClient, Depends(get_storage_client)]


@router.get("", response_model=list[FileVersionResponse])
async def get_versions(
    file_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> list[FileVersionResponse]:
    try:
        versions = await list_versions(db, user, file_id)
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return [FileVersionResponse.model_validate(version) for version in versions]


@router.post("/init", response_model=VersionInitResponse, status_code=201)
async def init_version(
    file_id: UUID,
    payload: VersionInitRequest,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> VersionInitResponse:
    try:
        result = await init_version_upload(
            db,
            storage,
            user,
            file_id,
            payload.size_bytes,
            payload.mime_type,
        )
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except FolderUnavailableError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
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
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create a version upload URL",
        ) from error
    return VersionInitResponse(
        version_id=result.version_id,
        upload_url=result.upload_url,
        expires_at=result.expires_at,
    )


@router.post("/{version_id}/complete", response_model=FileVersionResponse)
async def complete_version(
    file_id: UUID,
    version_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> FileVersionResponse:
    try:
        version = await complete_version_upload(
            db,
            storage,
            user,
            file_id,
            version_id,
        )
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except VersionUploadExpiredError as error:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=str(error)) from error
    except VersionUploadMissingError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except VersionUploadSizeMismatchError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not complete or evict the file version",
        ) from error
    return FileVersionResponse.model_validate(version)


@router.post("/{version_id}/restore", response_model=FileMetadataResponse)
async def restore_file_version(
    file_id: UUID,
    version_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> FileMetadataResponse:
    try:
        file = await restore_version(db, user, file_id, version_id)
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return FileMetadataResponse.model_validate(file)


@router.get("/{version_id}/download", response_model=VersionAccessResponse)
async def download_version(
    file_id: UUID,
    version_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> VersionAccessResponse:
    try:
        result = await get_version_access_url(
            db,
            storage,
            user,
            file_id,
            version_id,
        )
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return VersionAccessResponse(url=result.url, expires_in=result.expires_in)


@router.get("/{version_id}/preview", response_model=VersionAccessResponse)
async def preview_version(
    file_id: UUID,
    version_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> VersionAccessResponse:
    try:
        result = await get_version_access_url(
            db,
            storage,
            user,
            file_id,
            version_id,
            inline=True,
        )
    except VersionNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return VersionAccessResponse(url=result.url, expires_in=result.expires_in)
