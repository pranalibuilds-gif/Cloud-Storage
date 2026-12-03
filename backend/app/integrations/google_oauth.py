from urllib.parse import urlencode

import httpx
from pydantic import BaseModel, EmailStr, Field, ValidationError

from app.core.config import Settings

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleOAuthError(RuntimeError):
    pass


class GoogleProfile(BaseModel):
    sub: str = Field(min_length=1, max_length=255)
    email: EmailStr
    email_verified: bool
    name: str | None = Field(default=None, max_length=255)


def build_authorization_url(
    state: str,
    code_challenge: str,
    settings: Settings,
) -> str:
    if not settings.google_client_id or not settings.google_redirect_uri:
        raise GoogleOAuthError("Google OAuth client settings are incomplete")
    query = urlencode(
        {
            "client_id": settings.google_client_id,
            "redirect_uri": settings.google_redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
        }
    )
    return f"{GOOGLE_AUTHORIZE_URL}?{query}"


async def exchange_code_for_profile(
    code: str,
    code_verifier: str,
    settings: Settings,
) -> GoogleProfile:
    if (
        not settings.google_client_id
        or settings.google_client_secret is None
        or settings.google_redirect_uri is None
    ):
        raise GoogleOAuthError("Google OAuth client settings are incomplete")

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            token_response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret.get_secret_value(),
                    "redirect_uri": settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": code_verifier,
                },
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            if not isinstance(token_data, dict):
                raise GoogleOAuthError("Google token response was not an object")
            access_token = token_data.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                raise GoogleOAuthError("Google token response did not contain an access token")

            profile_response = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            profile_response.raise_for_status()
            return GoogleProfile.model_validate(profile_response.json())
    except httpx.HTTPError as error:
        raise GoogleOAuthError("Google OAuth request failed") from error
    except (ValueError, ValidationError) as error:
        raise GoogleOAuthError("Google returned an invalid OAuth response") from error
