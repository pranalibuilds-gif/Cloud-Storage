from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.db.session import get_db
from app.schemas.search import (
    SearchCategory,
    SearchItem,
    SearchResponse,
    SearchSortField,
    SortOrder,
)
from app.services.search_service import search_resources

router = APIRouter(prefix="/search", tags=["search"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]


@router.get("", response_model=SearchResponse)
async def search(
    user: CurrentUser,
    db: DatabaseSession,
    query: Annotated[str | None, Query(alias="q", max_length=255)] = None,
    category: SearchCategory | None = None,
    starred: bool = False,
    sort_by: SearchSortField = "name",
    sort_order: SortOrder = "asc",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SearchResponse:
    results = await search_resources(
        db,
        user.id,
        query=query,
        category=category,
        starred_only=starred,
        sort_by=sort_by,
        sort_order=sort_order,
        limit=limit,
        offset=offset,
    )
    return SearchResponse(
        items=[SearchItem.model_validate(item) for item in results.items],
        total=results.total,
        limit=limit,
        offset=offset,
    )
