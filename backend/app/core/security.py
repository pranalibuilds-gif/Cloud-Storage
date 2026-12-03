import hashlib
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from app.core.config import Settings, get_settings

TokenType = Literal["access", "refresh"]
password_hasher = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hasher.hash("not-a-real-user-password")


@dataclass(frozen=True)
class TokenClaims:
    user_id: UUID
    token_id: UUID
    token_type: TokenType


class TokenValidationError(ValueError):
    pass


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, encoded_hash: str | None) -> bool:
    if encoded_hash is None:
        encoded_hash = _DUMMY_PASSWORD_HASH
    try:
        return password_hasher.verify(password, encoded_hash)
    except (HashVerificationError, UnknownHashError):
        return False


def _encode_token(
    user_id: UUID,
    token_id: UUID,
    token_type: TokenType,
    settings: Settings,
) -> str:
    now = datetime.now(UTC)
    lifetime = (
        timedelta(minutes=settings.access_token_minutes)
        if token_type == "access"
        else timedelta(days=settings.refresh_token_days)
    )
    secret = (
        settings.jwt_access_secret.get_secret_value()
        if token_type == "access"
        else settings.jwt_refresh_secret.get_secret_value()
    )
    return jwt.encode(
        {
            "sub": str(user_id),
            "jti": str(token_id),
            "token_type": token_type,
            "iat": now,
            "exp": now + lifetime,
            "iss": settings.app_name,
        },
        secret,
        algorithm="HS256",
    )


def create_access_token(user_id: UUID, settings: Settings | None = None) -> str:
    active_settings = settings or get_settings()
    return _encode_token(user_id, uuid4(), "access", active_settings)


def create_refresh_token(
    user_id: UUID,
    token_id: UUID,
    settings: Settings | None = None,
) -> str:
    active_settings = settings or get_settings()
    return _encode_token(user_id, token_id, "refresh", active_settings)


def create_public_link_session_token(
    link_id: UUID,
    settings: Settings | None = None,
) -> str:
    active_settings = settings or get_settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "link_id": str(link_id),
            "jti": str(uuid4()),
            "token_type": "public_link",
            "iat": now,
            "exp": now + timedelta(minutes=15),
            "iss": active_settings.app_name,
        },
        active_settings.jwt_access_secret.get_secret_value(),
        algorithm="HS256",
    )


def decode_public_link_session_token(
    token: str,
    settings: Settings | None = None,
) -> UUID:
    active_settings = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            active_settings.jwt_access_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer=active_settings.app_name,
            options={"require": ["exp", "iat", "iss", "jti", "link_id", "token_type"]},
        )
        if payload["token_type"] != "public_link":
            raise TokenValidationError("Token is not a public-link session")
        return UUID(payload["link_id"])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as error:
        if isinstance(error, TokenValidationError):
            raise
        raise TokenValidationError("Invalid or expired public-link session") from error


def set_public_link_cookie(
    response,
    token: str,
    path: str,
    settings: Settings | None = None,
) -> None:
    active_settings = settings or get_settings()
    response.set_cookie(
        "public_link_token",
        token,
        max_age=15 * 60,
        httponly=True,
        secure=active_settings.cookie_secure,
        samesite=active_settings.cookie_same_site,
        path=path,
        domain=active_settings.cookie_domain,
    )


def decode_token(
    token: str,
    expected_type: TokenType,
    settings: Settings | None = None,
) -> TokenClaims:
    active_settings = settings or get_settings()
    secret = (
        active_settings.jwt_access_secret.get_secret_value()
        if expected_type == "access"
        else active_settings.jwt_refresh_secret.get_secret_value()
    )
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=active_settings.app_name,
            options={"require": ["exp", "iat", "iss", "jti", "sub", "token_type"]},
        )
        if payload["token_type"] != expected_type:
            raise TokenValidationError("Token type does not match the endpoint")
        return TokenClaims(
            user_id=UUID(payload["sub"]),
            token_id=UUID(payload["jti"]),
            token_type=expected_type,
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as error:
        if isinstance(error, TokenValidationError):
            raise
        raise TokenValidationError("Invalid or expired token") from error


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def set_auth_cookies(
    response,
    access_token: str,
    refresh_token: str,
    settings: Settings | None = None,
) -> None:
    active_settings = settings or get_settings()
    response.set_cookie(
        "access_token",
        access_token,
        max_age=active_settings.access_token_minutes * 60,
        httponly=True,
        secure=active_settings.cookie_secure,
        samesite=active_settings.cookie_same_site,
        path="/",
        domain=active_settings.cookie_domain,
    )
    response.set_cookie(
        "refresh_token",
        refresh_token,
        max_age=active_settings.refresh_token_days * 24 * 60 * 60,
        httponly=True,
        secure=active_settings.cookie_secure,
        samesite=active_settings.cookie_same_site,
        path=f"{active_settings.api_v1_prefix}/auth",
        domain=active_settings.cookie_domain,
    )


def clear_auth_cookies(response, settings: Settings | None = None) -> None:
    active_settings = settings or get_settings()
    response.delete_cookie(
        "access_token",
        path="/",
        domain=active_settings.cookie_domain,
        secure=active_settings.cookie_secure,
        httponly=True,
        samesite=active_settings.cookie_same_site,
    )
    response.delete_cookie(
        "refresh_token",
        path=f"{active_settings.api_v1_prefix}/auth",
        domain=active_settings.cookie_domain,
        secure=active_settings.cookie_secure,
        httponly=True,
        samesite=active_settings.cookie_same_site,
    )
    response.delete_cookie(
        "csrf_token",
        path="/",
        domain=active_settings.cookie_domain,
        secure=active_settings.cookie_secure,
        samesite=active_settings.cookie_same_site,
    )


def set_csrf_cookie(response, settings: Settings | None = None) -> str:
    active_settings = settings or get_settings()
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        "csrf_token",
        token,
        max_age=12 * 60 * 60,
        httponly=False,
        secure=active_settings.cookie_secure,
        samesite=active_settings.cookie_same_site,
        path="/",
        domain=active_settings.cookie_domain,
    )
    return token
