from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.integrations.storage import StorageClient, StorageError, get_storage_client
from app.schemas.multipart import (
    MultipartCompleteRequest,
    MultipartCompleteResponse,
    MultipartFileResponse,
    MultipartInitRequest,
    MultipartInitResponse,
    MultipartPartURLRequest,
    MultipartPartURLResponse,
)
from app.services.multipart_service import (
    InvalidMultipartPartsError,
    MultipartObjectSizeMismatchError,
    MultipartUploadExpiredError,
    MultipartUploadNotFoundError,
    MultipartUploadStatusError,
    abort_multipart_upload,
    complete_multipart_upload,
    get_multipart_part_url,
    init_multipart_upload,
)
from app.services.permission_service import FolderPermissionDeniedError
from app.services.quota_service import (
    FileSizeLimitError,
    FolderUnavailableError,
    QuotaExceededError,
)

router = APIRouter(prefix="/files/multipart", tags=["multipart"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]
StorageDependency = Annotated[StorageClient, Depends(get_storage_client)]


@router.post("/init", response_model=MultipartInitResponse, status_code=201)
async def init_multipart(
    payload: MultipartInitRequest,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> MultipartInitResponse:
    try:
        result = await init_multipart_upload(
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
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "multipart_size_too_small",
                "minimum_bytes": error.maximum_bytes,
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
            detail="Object storage could not create the multipart upload",
        ) from error

    return MultipartInitResponse(
        upload_id=result.multipart_upload_id,
        file=MultipartFileResponse.model_validate(result.file),
        expires_at=result.expires_at,
    )


@router.post("/{upload_id}/part-url", response_model=MultipartPartURLResponse)
async def multipart_part_url(
    upload_id: str,
    payload: MultipartPartURLRequest,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> MultipartPartURLResponse:
    try:
        result = await get_multipart_part_url(
            db,
            storage,
            user,
            upload_id,
            payload.part_number,
        )
    except MultipartUploadNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MultipartUploadExpiredError as error:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=str(error)) from error
    except MultipartUploadStatusError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create a multipart part URL",
        ) from error
    return MultipartPartURLResponse(url=result.url, expires_in=result.expires_in)


@router.post("/{upload_id}/complete", response_model=MultipartCompleteResponse)
async def multipart_complete(
    upload_id: str,
    payload: MultipartCompleteRequest,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> MultipartCompleteResponse:
    parts = [{"PartNumber": part.part_number, "ETag": part.etag} for part in payload.parts]
    try:
        file = await complete_multipart_upload(
            db,
            storage,
            user,
            upload_id,
            parts,
        )
    except MultipartUploadNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MultipartUploadExpiredError as error:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=str(error)) from error
    except MultipartUploadStatusError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except InvalidMultipartPartsError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except MultipartObjectSizeMismatchError as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not complete the multipart upload",
        ) from error
    return MultipartCompleteResponse(file=MultipartFileResponse.model_validate(file))


@router.post("/{upload_id}/abort")
async def multipart_abort(
    upload_id: str,
    user: CurrentUser,
    db: DatabaseSession,
    storage: StorageDependency,
) -> dict[str, bool]:
    try:
        await abort_multipart_upload(db, storage, user, upload_id)
    except MultipartUploadNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except MultipartUploadStatusError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except FolderPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not abort the multipart upload",
        ) from error
    return {"aborted": True}
