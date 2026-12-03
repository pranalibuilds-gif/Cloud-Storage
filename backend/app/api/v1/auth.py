import base64
import hashlib
import hmac
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.config import get_settings
from app.core.rate_limit import limit_from_settings, limiter
from app.core.security import (
    clear_auth_cookies,
    set_auth_cookies,
    set_csrf_cookie,
)
from app.db.session import get_db
from app.integrations.google_oauth import (
    GoogleOAuthError,
    build_authorization_url,
    exchange_code_for_profile,
)
from app.schemas.auth import CSRFResponse, LoginRequest, RegisterRequest, UserProfileResponse
from app.services.auth_service import (
    DuplicateEmailError,
    GoogleAccountConflictError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    RefreshTokenReplayError,
    authenticate_user,
    google_oauth_login,
    register_user,
    revoke_refresh_token,
    rotate_refresh_token,
)
from app.services.quota_service import get_user_used_bytes

router = APIRouter(prefix="/auth", tags=["authentication"])
DatabaseSession = Annotated[AsyncSession, Depends(get_db)]

_OAUTH_STATE_COOKIE = "google_oauth_state"
_OAUTH_VERIFIER_COOKIE = "google_code_verifier"


def _oauth_cookie_path() -> str:
    settings = get_settings()
    return f"{settings.api_v1_prefix}/auth/google/callback"


def _clear_oauth_cookies(response: Response) -> None:
    settings = get_settings()
    for name in (_OAUTH_STATE_COOKIE, _OAUTH_VERIFIER_COOKIE):
        response.delete_cookie(
            name,
            path=_oauth_cookie_path(),
            domain=settings.cookie_domain,
            secure=settings.cookie_secure,
            httponly=True,
            samesite=settings.cookie_same_site,
        )


def _set_login_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    set_auth_cookies(response, access_token, refresh_token)
    set_csrf_cookie(response)


@router.get("/csrf", response_model=CSRFResponse)
async def get_csrf_token(response: Response) -> CSRFResponse:
    return CSRFResponse(csrf_token=set_csrf_cookie(response))


@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit(limit_from_settings("rate_limit_register"))
async def register(
    request: Request,
    payload: RegisterRequest,
    response: Response,
    db: DatabaseSession,
) -> dict[str, str]:
    try:
        session = await register_user(db, payload.email, payload.password, payload.full_name)
    except DuplicateEmailError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    _set_login_cookies(response, session.access_token, session.refresh_token)
    return {"status": "registered"}


@router.post("/login")
@limiter.limit(limit_from_settings("rate_limit_login"))
async def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: DatabaseSession,
) -> dict[str, str]:
    try:
        session = await authenticate_user(db, payload.email, payload.password)
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
    _set_login_cookies(response, session.access_token, session.refresh_token)
    return {"status": "authenticated"}


@router.post("/refresh")
@limiter.limit(limit_from_settings("rate_limit_refresh"))
async def refresh(request: Request, db: DatabaseSession) -> Response:
    token = request.cookies.get("refresh_token")
    try:
        if token is None:
            raise InvalidRefreshTokenError("Refresh token is missing")
        session = await rotate_refresh_token(db, token)
    except (InvalidRefreshTokenError, RefreshTokenReplayError):
        response = JSONResponse(
            {"detail": "Refresh token is invalid or expired"},
            status_code=status.HTTP_401_UNAUTHORIZED,
            headers={"WWW-Authenticate": "Bearer"},
        )
        clear_auth_cookies(response)
        return response

    response = JSONResponse({"status": "refreshed"})
    _set_login_cookies(response, session.access_token, session.refresh_token)
    return response


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, db: DatabaseSession) -> Response:
    await revoke_refresh_token(db, request.cookies.get("refresh_token"))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(response)
    return response


@router.get("/me", response_model=UserProfileResponse)
async def get_me(user: CurrentUser, db: DatabaseSession) -> UserProfileResponse:
    return UserProfileResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        used_bytes=await get_user_used_bytes(db, user.id),
        quota_limit_bytes=user.quota_limit_bytes,
        created_at=user.created_at,
    )


@router.get("/google/login")
async def google_login() -> Response:
    settings = get_settings()
    if (
        not settings.google_client_id
        or settings.google_client_secret is None
        or not settings.google_redirect_uri
    ):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured",
        )

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    code_challenge = challenge.decode("ascii").rstrip("=")
    try:
        authorization_url = build_authorization_url(state, code_challenge, settings)
    except GoogleOAuthError as error:
        raise HTTPException(status_code=503, detail="Google OAuth is not configured") from error

    response = RedirectResponse(authorization_url, status_code=status.HTTP_302_FOUND)
    cookie_options = {
        "max_age": 600,
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_same_site,
        "path": _oauth_cookie_path(),
        "domain": settings.cookie_domain,
    }
    response.set_cookie(_OAUTH_STATE_COOKIE, state, **cookie_options)
    response.set_cookie(_OAUTH_VERIFIER_COOKIE, verifier, **cookie_options)
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    db: DatabaseSession,
    code: str | None = None,
    state: str | None = None,
) -> Response:
    state_cookie = request.cookies.get(_OAUTH_STATE_COOKIE)
    verifier = request.cookies.get(_OAUTH_VERIFIER_COOKIE)
    if (
        not code
        or not state
        or not state_cookie
        or not verifier
        or not state.isascii()
        or not state_cookie.isascii()
        or not hmac.compare_digest(state, state_cookie)
    ):
        raise HTTPException(status_code=400, detail="Invalid Google OAuth state")

    settings = get_settings()
    try:
        profile = await exchange_code_for_profile(code, verifier, settings)
        session = await google_oauth_login(db, profile)
    except GoogleOAuthError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google OAuth verification failed",
        ) from error
    except InvalidCredentialsError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        ) from error
    except GoogleAccountConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    response = RedirectResponse(
        f"{settings.frontend_url.rstrip('/')}/drive",
        status_code=status.HTTP_303_SEE_OTHER,
    )
    _set_login_cookies(response, session.access_token, session.refresh_token)
    _clear_oauth_cookies(response)
    return response
