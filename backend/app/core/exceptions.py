import logging

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.security_headers import security_response_headers

logger = logging.getLogger(__name__)


async def unhandled_exception_handler(request: Request, error: Exception) -> JSONResponse:
    logger.error(
        "Unhandled request exception",
        exc_info=(type(error), error, error.__traceback__),
    )
    settings = get_settings()
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
        headers=security_response_headers(request.url.path, settings.api_v1_prefix),
    )
