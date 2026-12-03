from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.config import get_settings
from app.core.rate_limit import limit_from_settings, limiter
from app.core.security import (
    TokenValidationError,
    create_public_link_session_token,
    decode_public_link_session_token,
    set_public_link_cookie,
    verify_password,
)
from app.db.session import get_db
from app.integrations.storage import StorageClient, StorageError, get_storage_client
from app.models.link_share import LinkShare
from app.schemas.file import FileAccessResponse, FileMetadataResponse, FilePreviewResponse
from app.schemas.folder import FolderMetadataResponse
from app.schemas.public_link import (
    PublicLinkCreateRequest,
    PublicLinkListResponse,
    PublicLinkResponse,
    PublicLinkSummary,
    PublicPasswordRequest,
    PublicPasswordResponse,
    PublicResourceResponse,
)
from app.services.folder_service import FolderContents
from app.services.public_link_service import (
    CreatedPublicLink,
    PublicLinkNotFoundError,
    PublicLinkOwnerOnlyError,
    PublicPasswordRequiredError,
    create_public_link,
    get_active_public_link,
    get_public_file_access,
    get_public_folder_contents,
    list_public_links,
    revoke_public_link,
)

router = APIRouter(tags=["public links"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]
StorageDependency = Annotated[StorageClient, Depends(get_storage_client)]
ResourceType = Literal["file", "folder"]


def _management_response(
    created: CreatedPublicLink,
    request: Request,
) -> PublicLinkResponse:
    settings = get_settings()
    public_path = f"{settings.api_v1_prefix}/public/{created.token}"
    public_url = f"{str(request.base_url).rstrip('/')}{public_path}"
    return PublicLinkResponse(
        id=created.link.id,
        resource_type=created.link.resource_type,
        resource_id=created.link.resource_id,
        resource_name=created.resource_name,
        public_url=public_url,
        expires_at=created.link.expires_at,
        created_at=created.link.created_at,
    )


def _public_link_session_valid(request: Request, link_id: UUID) -> bool:
    token = request.cookies.get("public_link_token")
    if not token:
        return False
    try:
        return decode_public_link_session_token(token) == link_id
    except TokenValidationError:
        return False


def _require_password_session(request: Request, link: LinkShare) -> None:
    if link.password_hash is not None and not _public_link_session_valid(request, link.id):
        raise PublicPasswordRequiredError("Verify the public link password first")


def _folder_response(
    contents: FolderContents,
) -> tuple[
    FolderMetadataResponse,
    list[FolderMetadataResponse],
    list[FolderMetadataResponse],
    list[FileMetadataResponse],
]:
    if contents.folder is None:
        raise PublicLinkNotFoundError("Linked folder is not available")
    return (
        FolderMetadataResponse.model_validate(contents.folder),
        [FolderMetadataResponse.model_validate(item) for item in contents.breadcrumbs],
        [FolderMetadataResponse.model_validate(item) for item in contents.folders],
        [FileMetadataResponse.model_validate(item) for item in contents.files],
    )


@router.post("/public-links", response_model=PublicLinkResponse, status_code=201)
async def create_public_link_route(
    payload: PublicLinkCreateRequest,
    request: Request,
    user: CurrentUser,
    db: DatabaseSession,
) -> PublicLinkResponse:
    try:
        created = await create_public_link(
            db,
            user,
            payload.resource_type,
            payload.resource_id,
            payload.password,
            payload.expires_at,
        )
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicLinkOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return _management_response(created, request)


@router.get("/public-links", response_model=PublicLinkListResponse)
async def get_public_links(
    user: CurrentUser,
    db: DatabaseSession,
    resource_type: ResourceType,
    resource_id: UUID,
) -> PublicLinkListResponse:
    try:
        links = await list_public_links(db, user, resource_type, resource_id)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicLinkOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return PublicLinkListResponse(
        items=[
            PublicLinkSummary(
                id=link.id,
                resource_type=link.resource_type,
                resource_id=link.resource_id,
                resource_name=name,
                has_password=link.password_hash is not None,
                expires_at=link.expires_at,
                created_at=link.created_at,
            )
            for link, name in links
        ]
    )


@router.delete("/public-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_public_link_route(
    link_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> Response:
    try:
        await revoke_public_link(db, user, link_id)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicLinkOwnerOnlyError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/public/{token}", response_model=PublicResourceResponse)
async def get_public_resource(
    token: str,
    request: Request,
    db: DatabaseSession,
) -> PublicResourceResponse:
    try:
        link, resource = await get_active_public_link(db, token)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error

    if link.password_hash is not None and not _public_link_session_valid(request, link.id):
        return PublicResourceResponse(
            requires_password=True,
            resource_type=link.resource_type,
            resource_name=resource.name,
        )
    if link.resource_type == "file":
        return PublicResourceResponse(
            requires_password=False,
            resource_type="file",
            resource_name=resource.name,
            file=FileMetadataResponse.model_validate(resource),
        )

    try:
        contents = await get_public_folder_contents(db, link, resource.id)
        folder, breadcrumbs, folders, files = _folder_response(contents)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return PublicResourceResponse(
        requires_password=False,
        resource_type="folder",
        resource_name=resource.name,
        folder=folder,
        breadcrumbs=breadcrumbs,
        folders=folders,
        files=files,
    )


@router.post(
    "/public/{token}/verify-password",
    response_model=PublicPasswordResponse,
)
@limiter.limit(limit_from_settings("rate_limit_public_password"))
async def verify_public_password(
    token: str,
    request: Request,
    payload: PublicPasswordRequest,
    response: Response,
    db: DatabaseSession,
) -> PublicPasswordResponse:
    try:
        link, _ = await get_active_public_link(db, token)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    if link.password_hash is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This public link does not require a password",
        )
    if not verify_password(payload.password, link.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Public link password is incorrect",
        )
    session_token = create_public_link_session_token(link.id)
    set_public_link_cookie(
        response,
        session_token,
        f"{get_settings().api_v1_prefix}/public/{token}",
    )
    return PublicPasswordResponse(verified=True)


@router.get(
    "/public/{token}/folders/{folder_id}",
    response_model=PublicResourceResponse,
)
async def get_public_folder(
    token: str,
    folder_id: UUID,
    request: Request,
    db: DatabaseSession,
) -> PublicResourceResponse:
    try:
        link, resource = await get_active_public_link(db, token)
        _require_password_session(request, link)
        contents = await get_public_folder_contents(db, link, folder_id)
        folder, breadcrumbs, folders, files = _folder_response(contents)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicPasswordRequiredError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
    return PublicResourceResponse(
        requires_password=False,
        resource_type="folder",
        resource_name=resource.name,
        folder=folder,
        breadcrumbs=breadcrumbs,
        folders=folders,
        files=files,
    )


@router.get("/public/{token}/files/{file_id}/download", response_model=FileAccessResponse)
async def download_public_file(
    token: str,
    file_id: UUID,
    request: Request,
    db: DatabaseSession,
    storage: StorageDependency,
) -> FileAccessResponse:
    try:
        link, _ = await get_active_public_link(db, token)
        _require_password_session(request, link)
        access = await get_public_file_access(db, storage, link, file_id)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicPasswordRequiredError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
    except StorageError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Object storage could not create a download URL",
        ) from error
    return FileAccessResponse(url=access.url, expires_in=access.expires_in)


@router.get("/public/{token}/files/{file_id}/preview", response_model=FilePreviewResponse)
async def preview_public_file(
    token: str,
    file_id: UUID,
    request: Request,
    db: DatabaseSession,
    storage: StorageDependency,
) -> FilePreviewResponse:
    try:
        link, _ = await get_active_public_link(db, token)
        _require_password_session(request, link)
        access = await get_public_file_access(db, storage, link, file_id, inline=True)
    except PublicLinkNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except PublicPasswordRequiredError as error:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error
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
