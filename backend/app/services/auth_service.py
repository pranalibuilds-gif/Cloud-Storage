import hmac
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import (
    TokenValidationError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.integrations.google_oauth import GoogleProfile
from app.models.refresh_token import RefreshToken
from app.models.user import User


class DuplicateEmailError(ValueError):
    pass


class InvalidCredentialsError(ValueError):
    pass


class InvalidRefreshTokenError(ValueError):
    pass


class RefreshTokenReplayError(ValueError):
    pass


class GoogleAccountConflictError(ValueError):
    pass


@dataclass(frozen=True)
class AuthSession:
    user: User
    access_token: str
    refresh_token: str


def _issue_session(db: AsyncSession, user: User) -> AuthSession:
    settings = get_settings()
    token_id = uuid4()
    refresh_token = create_refresh_token(user.id, token_id, settings)
    access_token = create_access_token(user.id, settings)
    db.add(
        RefreshToken(
            id=token_id,
            user_id=user.id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
        )
    )
    return AuthSession(user, access_token, refresh_token)


async def register_user(
    db: AsyncSession,
    email: str,
    password: str,
    full_name: str | None,
) -> AuthSession:
    normalized_email = email.strip().lower()
    try:
        async with db.begin():
            existing = await db.scalar(
                select(User.id).where(func.lower(User.email) == normalized_email)
            )
            if existing is not None:
                raise DuplicateEmailError("An account with this email already exists")
            user = User(
                email=normalized_email,
                password_hash=hash_password(password),
                full_name=full_name,
            )
            db.add(user)
            await db.flush()
            session = _issue_session(db, user)
    except IntegrityError as error:
        await db.rollback()
        existing = await db.scalar(
            select(User.id).where(func.lower(User.email) == normalized_email)
        )
        if existing is not None:
            raise DuplicateEmailError("An account with this email already exists") from error
        raise
    return session


async def authenticate_user(
    db: AsyncSession,
    email: str,
    password: str,
) -> AuthSession:
    normalized_email = email.strip().lower()
    user = await db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    password_valid = verify_password(password, user.password_hash if user else None)
    if user is None or not password_valid:
        raise InvalidCredentialsError("Email or password is incorrect")

    session = _issue_session(db, user)
    await db.commit()
    return session


async def rotate_refresh_token(db: AsyncSession, token: str) -> AuthSession:
    try:
        claims = decode_token(token, "refresh")
    except TokenValidationError as error:
        raise InvalidRefreshTokenError("Refresh token is invalid or expired") from error

    replay_detected = False
    session: AuthSession | None = None
    now = datetime.now(UTC)
    async with db.begin():
        stored = await db.scalar(
            select(RefreshToken).where(RefreshToken.id == claims.token_id).with_for_update()
        )
        if (
            stored is None
            or stored.user_id != claims.user_id
            or not hmac.compare_digest(stored.token_hash, hash_refresh_token(token))
            or stored.expires_at <= now
        ):
            raise InvalidRefreshTokenError("Refresh token is invalid or expired")

        if stored.revoked_at is not None:
            await db.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.user_id == stored.user_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=func.now())
                .execution_options(synchronize_session=False)
            )
            replay_detected = True
        else:
            stored.revoked_at = now
            user = await db.get(User, stored.user_id)
            if user is None:
                raise InvalidRefreshTokenError("Refresh token user no longer exists")
            session = _issue_session(db, user)

    if replay_detected:
        raise RefreshTokenReplayError("Refresh token reuse detected; sessions were revoked")
    if session is None:
        raise InvalidRefreshTokenError("Refresh token could not be rotated")
    return session


async def revoke_refresh_token(db: AsyncSession, token: str | None) -> None:
    if not token:
        return
    try:
        claims = decode_token(token, "refresh")
    except TokenValidationError:
        return

    async with db.begin():
        stored = await db.scalar(
            select(RefreshToken).where(RefreshToken.id == claims.token_id).with_for_update()
        )
        if (
            stored is not None
            and stored.user_id == claims.user_id
            and hmac.compare_digest(stored.token_hash, hash_refresh_token(token))
            and stored.revoked_at is None
        ):
            stored.revoked_at = datetime.now(UTC)


async def google_oauth_login(db: AsyncSession, profile: GoogleProfile) -> AuthSession:
    if not profile.email_verified:
        raise InvalidCredentialsError("Google account email is not verified")

    email = str(profile.email).strip().lower()
    try:
        async with db.begin():
            user = await db.scalar(
                select(User).where(
                    User.oauth_provider == "google",
                    User.oauth_sub == profile.sub,
                )
            )
            if user is None:
                user = await db.scalar(
                    select(User).where(func.lower(User.email) == email).with_for_update()
                )
                if user is not None:
                    if user.oauth_provider is not None and (
                        user.oauth_provider != "google" or user.oauth_sub != profile.sub
                    ):
                        raise GoogleAccountConflictError(
                            "This email is already linked to a different OAuth identity"
                        )
                    user.oauth_provider = "google"
                    user.oauth_sub = profile.sub
                    if profile.name and not user.full_name:
                        user.full_name = profile.name
                else:
                    user = User(
                        email=email,
                        oauth_provider="google",
                        oauth_sub=profile.sub,
                        full_name=profile.name,
                    )
                    db.add(user)
                    await db.flush()
            session = _issue_session(db, user)
    except IntegrityError as error:
        await db.rollback()
        user = await db.scalar(
            select(User).where(
                User.oauth_provider == "google",
                User.oauth_sub == profile.sub,
            )
        )
        if user is None:
            raise GoogleAccountConflictError(
                "Google account could not be linked because the email is already in use"
            ) from error
        session = _issue_session(db, user)
        await db.commit()
    return session
