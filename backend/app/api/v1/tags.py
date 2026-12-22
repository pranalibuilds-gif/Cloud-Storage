from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.tag import (
    FileTagRequest,
    TagCreateRequest,
    TaggedFileResponse,
    TagResponse,
    TagUpdateRequest,
)
from app.services.tag_service import (
    TagConflictError,
    TagNotFoundError,
    TagPermissionDeniedError,
    attach_tag,
    create_tag,
    delete_tag,
    detach_tag,
    filter_files_by_tags,
    list_tags,
    update_tag,
)

router = APIRouter(prefix="/tags", tags=["tags"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=list[TagResponse])
async def get_tags(
    user: CurrentUser,
    db: DatabaseSession,
    search: str | None = Query(default=None),
) -> list[TagResponse]:
    tags = await list_tags(db, user, search)
    return [TagResponse.model_validate(tag) for tag in tags]


@router.post("", response_model=TagResponse, status_code=201)
async def create_workspace_tag(
    payload: TagCreateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> TagResponse:
    try:
        tag = await create_tag(db, user, payload.name)
    except TagConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return TagResponse.model_validate(tag)


@router.patch("/{tag_id}", response_model=TagResponse)
async def update_workspace_tag(
    tag_id: UUID,
    payload: TagUpdateRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> TagResponse:
    try:
        tag = await update_tag(db, user, tag_id, payload.name)
    except TagNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except TagPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except TagConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return TagResponse.model_validate(tag)


@router.delete("/{tag_id}", status_code=204)
async def delete_workspace_tag(
    tag_id: UUID,
    user: CurrentUser,
    db: DatabaseSession,
) -> None:
    try:
        await delete_tag(db, user, tag_id)
    except TagNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except TagPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error


@router.post("/files/{file_id}/attach")
async def attach_file_tag(
    file_id: UUID,
    payload: FileTagRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> dict[str, str]:
    try:
        await attach_tag(db, user, file_id, payload.tag_id)
    except TagNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except TagPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    except TagConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return {"attached": "true"}


@router.post("/files/{file_id}/detach")
async def detach_file_tag(
    file_id: UUID,
    payload: FileTagRequest,
    user: CurrentUser,
    db: DatabaseSession,
) -> dict[str, str]:
    try:
        await detach_tag(db, user, file_id, payload.tag_id)
    except TagNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except TagPermissionDeniedError as error:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(error)) from error
    return {"detached": "true"}


@router.get("/filter/files", response_model=list[TaggedFileResponse])
async def filter_tagged_files(
    user: CurrentUser,
    db: DatabaseSession,
    tag_id: Annotated[list[UUID] | None, Query()] = None,
    tag_ids: Annotated[list[UUID] | None, Query()] = None,
) -> list[TaggedFileResponse]:
    ids = list(tag_id or []) + list(tag_ids or [])
    files = await filter_files_by_tags(db, user, ids)
    return [TaggedFileResponse.model_validate(file) for file in files]
