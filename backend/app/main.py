import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.activities import router as activities_router
from app.api.v1.auth import router as auth_router
from app.api.v1.files import router as files_router
from app.api.v1.folders import router as folders_router
from app.api.v1.multipart import router as multipart_router
from app.api.v1.public_links import router as public_links_router
from app.api.v1.quotas import router as quotas_router
from app.api.v1.search import router as search_router
from app.api.v1.shares import router as shares_router
from app.api.v1.tags import router as tags_router
from app.api.v1.trash import router as trash_router
from app.api.v1.versions import router as versions_router
from app.core.config import get_settings
from app.core.csrf import CSRFMiddleware
from app.core.exceptions import unhandled_exception_handler
from app.core.rate_limit import limiter
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.session import AsyncSessionFactory, engine, get_db
from app.integrations.storage import StorageClient, get_storage_client
from app.services.reaper_service import cleanup_expired_uploads
from app.services.retention_service import cleanup_expired_trash, prune_old_activities

settings = get_settings()
logger = logging.getLogger(__name__)
UPLOAD_REAPER_INTERVAL_SECONDS = 300


async def _run_upload_reaper(storage: StorageClient) -> None:
    while True:
        try:
            cleaned = await cleanup_expired_uploads(AsyncSessionFactory, storage)
            if cleaned:
                logger.info("Removed %s expired upload reservations", cleaned)
            pruned = await prune_old_activities(AsyncSessionFactory)
            if pruned:
                logger.info("Pruned %s expired activity records", pruned)
            trash_cleaned = await cleanup_expired_trash(AsyncSessionFactory, storage)
            if trash_cleaned:
                logger.info("Purged %s expired trash items", trash_cleaned)
        except SQLAlchemyError:
            logger.exception("Upload reservation cleanup failed")
        await asyncio.sleep(UPLOAD_REAPER_INTERVAL_SECONDS)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    reaper_task = asyncio.create_task(_run_upload_reaper(get_storage_client()))
    try:
        yield
    finally:
        reaper_task.cancel()
        with suppress(asyncio.CancelledError):
            await reaper_task
        await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)
app.add_middleware(CSRFMiddleware, allowed_origins=settings.cors_origins)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
    expose_headers=["Retry-After"],
)
app.add_middleware(SecurityHeadersMiddleware, api_v1_prefix=settings.api_v1_prefix)

app.include_router(auth_router, prefix=settings.api_v1_prefix)
app.include_router(files_router, prefix=settings.api_v1_prefix)
app.include_router(multipart_router, prefix=settings.api_v1_prefix)
app.include_router(folders_router, prefix=settings.api_v1_prefix)
app.include_router(shares_router, prefix=settings.api_v1_prefix)
app.include_router(public_links_router, prefix=settings.api_v1_prefix)
app.include_router(search_router, prefix=settings.api_v1_prefix)
app.include_router(trash_router, prefix=settings.api_v1_prefix)
app.include_router(versions_router, prefix=settings.api_v1_prefix)
app.include_router(tags_router, prefix=settings.api_v1_prefix)
app.include_router(quotas_router, prefix=settings.api_v1_prefix)
app.include_router(activities_router, prefix=settings.api_v1_prefix)


@app.get(f"{settings.api_v1_prefix}/health", tags=["health"])
async def health(db: Annotated[AsyncSession, Depends(get_db)]) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}
