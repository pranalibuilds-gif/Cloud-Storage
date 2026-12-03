import base64
import hashlib
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

ORIGIN = "http://localhost:5173"
API = "/api/v1/auth"


@pytest_asyncio.fixture
async def tracked_emails():
    emails: set[str] = set()
    yield emails

    if not emails:
        return

    from app.db.session import AsyncSessionFactory
    from app.models.file import File
    from app.models.folder import Folder
    from app.models.link_share import LinkShare
    from app.models.refresh_token import RefreshToken
    from app.models.share import Share
    from app.models.user import User

    async with AsyncSessionFactory() as db:
        async with db.begin():
            user_ids = list(await db.scalars(select(User.id).where(User.email.in_(emails))))
            if user_ids:
                await db.execute(delete(File).where(File.owner_id.in_(user_ids)))
                await db.execute(delete(Folder).where(Folder.owner_id.in_(user_ids)))
                await db.execute(
                    delete(Share).where(
                        (Share.shared_by_id.in_(user_ids)) | (Share.shared_with_id.in_(user_ids))
                    )
                )
                await db.execute(delete(LinkShare).where(LinkShare.created_by_id.in_(user_ids)))
                await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))


@pytest_asyncio.fixture
async def auth_client(monkeypatch, tracked_emails):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "test-access-secret-for-phase-two-000000")
    monkeypatch.setenv("JWT_REFRESH_SECRET", "test-refresh-secret-for-phase-two-000000")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:5173"]')
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "phase-two-test-client")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "phase-two-test-secret")
    monkeypatch.setenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:8000/api/v1/auth/google/callback",
    )
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:5173")

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


async def _csrf_headers(client: httpx.AsyncClient) -> dict[str, str]:
    response = await client.get(f"{API}/csrf")
    assert response.status_code == 200
    return {
        "Origin": ORIGIN,
        "X-CSRF-Token": response.json()["csrf_token"],
    }


def _email() -> str:
    return f"phase2-{uuid4().hex}@example.com"


def _cookie_headers(response: httpx.Response) -> dict[str, str]:
    cookies = SimpleCookie()
    for header in response.headers.get_list("set-cookie"):
        cookies.load(header)
    return {name: morsel.OutputString() for name, morsel in cookies.items()}


async def _register(
    client: httpx.AsyncClient,
    tracked_emails: set[str],
    email: str | None = None,
) -> tuple[dict, str]:
    address = email or _email()
    tracked_emails.add(address)
    headers = await _csrf_headers(client)
    response = await client.post(
        f"{API}/register",
        headers=headers,
        json={
            "email": address,
            "password": "Correct horse battery staple",
            "full_name": "Test User",
        },
    )
    assert response.status_code == 201, response.text
    profile = await client.get(f"{API}/me")
    assert profile.status_code == 200, profile.text
    refreshed_headers = await _csrf_headers(client)
    return profile.json(), refreshed_headers["X-CSRF-Token"]


@pytest.mark.asyncio
async def test_registration_login_cookie_flags_casefold_and_quota(auth_client, tracked_emails):
    email = _email()
    tracked_emails.add(email)
    csrf_response = await auth_client.get(f"{API}/csrf")
    headers = {
        "Origin": ORIGIN,
        "X-CSRF-Token": csrf_response.json()["csrf_token"],
    }
    csrf_cookie_header = next(
        value
        for value in csrf_response.headers.get_list("set-cookie")
        if value.startswith("csrf_token=")
    )
    assert "httponly" not in csrf_cookie_header.lower()

    response = await auth_client.post(
        f"{API}/register",
        headers=headers,
        json={
            "email": f"  {email.upper()}  ",
            "password": "Correct horse battery staple",
            "full_name": "  Test User  ",
        },
    )
    assert response.status_code == 201, response.text
    set_cookies = _cookie_headers(response)
    assert "httponly" in set_cookies["access_token"].lower()
    assert "path=/" in set_cookies["access_token"].lower()
    assert "httponly" in set_cookies["refresh_token"].lower()
    assert "path=/api/v1/auth" in set_cookies["refresh_token"].lower()
    assert "samesite=lax" in set_cookies["refresh_token"].lower()
    assert "csrf_token" in set_cookies
    assert "httponly" not in set_cookies["csrf_token"].lower()

    profile_response = await auth_client.get(f"{API}/me")
    assert profile_response.status_code == 200
    profile = profile_response.json()
    assert profile["email"] == email
    assert profile["used_bytes"] == 0
    assert profile["quota_limit_bytes"] == 1_073_741_824

    user_id = UUID(profile["id"])
    from app.db.session import AsyncSessionFactory
    from app.models.file import File

    now = datetime.now(UTC)
    async with AsyncSessionFactory() as db:
        db.add_all(
            [
                File(
                    owner_id=user_id,
                    name="active.bin",
                    mime_type="application/octet-stream",
                    size_bytes=100,
                    storage_key=f"test/{uuid4()}",
                    status="active",
                ),
                File(
                    owner_id=user_id,
                    name="trashed.bin",
                    mime_type="application/octet-stream",
                    size_bytes=200,
                    storage_key=f"test/{uuid4()}",
                    status="active",
                    deleted_at=now,
                ),
                File(
                    owner_id=user_id,
                    name="pending.bin",
                    mime_type="application/octet-stream",
                    size_bytes=300,
                    storage_key=f"test/{uuid4()}",
                    status="pending",
                    upload_expires_at=now + timedelta(minutes=15),
                ),
                File(
                    owner_id=user_id,
                    name="expired.bin",
                    mime_type="application/octet-stream",
                    size_bytes=400,
                    storage_key=f"test/{uuid4()}",
                    status="pending",
                    upload_expires_at=now - timedelta(minutes=1),
                ),
            ]
        )
        await db.commit()

    updated_profile = await auth_client.get(f"{API}/me")
    assert updated_profile.json()["used_bytes"] == 600

    headers = await _csrf_headers(auth_client)
    duplicate = await auth_client.post(
        f"{API}/register",
        headers=headers,
        json={"email": email.upper(), "password": "Correct horse battery staple"},
    )
    assert duplicate.status_code == 409

    headers = await _csrf_headers(auth_client)
    login_response = await auth_client.post(
        f"{API}/login",
        headers=headers,
        json={"email": email.upper(), "password": "Correct horse battery staple"},
    )
    assert login_response.status_code == 200
    login_cookies = _cookie_headers(login_response)
    assert "httponly" in login_cookies["access_token"].lower()
    assert "path=/api/v1/auth" in login_cookies["refresh_token"].lower()
    assert "csrf_token" in login_cookies
    assert "httponly" not in login_cookies["csrf_token"].lower()


@pytest.mark.asyncio
async def test_csrf_rejects_missing_mismatched_and_untrusted_origin(auth_client):
    valid_headers = await _csrf_headers(auth_client)
    assert (await auth_client.post(f"{API}/logout", headers={"Origin": ORIGIN})).status_code == 403
    assert (
        await auth_client.post(
            f"{API}/logout",
            headers={**valid_headers, "X-CSRF-Token": "incorrect"},
        )
    ).status_code == 403
    assert (await auth_client.post(f"{API}/refresh", headers={"Origin": ORIGIN})).status_code == 403
    assert (
        await auth_client.post(
            f"{API}/logout",
            headers={**valid_headers, "Origin": "https://attacker.example"},
        )
    ).status_code == 403
    assert (await auth_client.post(f"{API}/logout", headers=valid_headers)).status_code == 204


@pytest.mark.asyncio
async def test_unknown_login_verifies_dummy_password_hash(auth_client, monkeypatch):
    from app.services import auth_service

    verified_hashes = []

    def fake_verify_password(password, encoded_hash):
        verified_hashes.append(encoded_hash)
        return False

    monkeypatch.setattr(auth_service, "verify_password", fake_verify_password)
    headers = await _csrf_headers(auth_client)
    response = await auth_client.post(
        f"{API}/login",
        headers=headers,
        json={"email": _email(), "password": "Incorrect password"},
    )

    assert response.status_code == 401
    assert verified_hashes == [None]


@pytest.mark.asyncio
async def test_access_and_refresh_tokens_cannot_be_interchanged(auth_client):
    from app.core.security import (
        TokenValidationError,
        create_access_token,
        create_refresh_token,
        decode_token,
    )

    user_id = uuid4()
    access_token = create_access_token(user_id)
    refresh_token = create_refresh_token(user_id, uuid4())

    assert decode_token(access_token, "access").user_id == user_id
    assert decode_token(refresh_token, "refresh").user_id == user_id
    with pytest.raises(TokenValidationError):
        decode_token(access_token, "refresh")
    with pytest.raises(TokenValidationError):
        decode_token(refresh_token, "access")


@pytest.mark.asyncio
async def test_refresh_rotation_replay_revokes_all_user_sessions(
    auth_client,
    tracked_emails,
):
    email = _email()
    profile, csrf_token = await _register(auth_client, tracked_emails, email)
    original_refresh = auth_client.cookies.get("refresh_token")
    assert original_refresh

    from app.main import app

    second_transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=second_transport, base_url="http://testserver"
    ) as second_client:
        second_headers = await _csrf_headers(second_client)
        login = await second_client.post(
            f"{API}/login",
            headers=second_headers,
            json={"email": email, "password": "Correct horse battery staple"},
        )
        assert login.status_code == 200
        second_headers = await _csrf_headers(second_client)
        second_refresh = second_client.cookies.get("refresh_token")
        assert second_refresh

        rotated = await auth_client.post(
            f"{API}/refresh",
            headers={
                "Origin": ORIGIN,
                "X-CSRF-Token": csrf_token,
            },
        )
        assert rotated.status_code == 200
        assert auth_client.cookies.get("refresh_token") != original_refresh

        replay_transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=replay_transport, base_url="http://testserver"
        ) as replay_client:
            replay_headers = await _csrf_headers(replay_client)
            replay_client.cookies.set("refresh_token", original_refresh, path=API)
            replay = await replay_client.post(
                f"{API}/refresh",
                headers=replay_headers,
            )
            assert replay.status_code == 401

        second_replay = await second_client.post(
            f"{API}/refresh",
            headers=second_headers,
        )
        assert second_replay.status_code == 401

    assert UUID(profile["id"])


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token_and_clears_cookies(auth_client, tracked_emails):
    await _register(auth_client, tracked_emails)
    old_refresh = auth_client.cookies.get("refresh_token")
    assert old_refresh
    headers = await _csrf_headers(auth_client)

    response = await auth_client.post(f"{API}/logout", headers=headers)
    assert response.status_code == 204
    clear_headers = response.headers.get_list("set-cookie")
    assert any(
        "refresh_token=" in value and "max-age=0" in value.lower() for value in clear_headers
    )
    assert (await auth_client.get(f"{API}/me")).status_code == 401

    from app.main import app

    replay_transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=replay_transport, base_url="http://testserver"
    ) as replay_client:
        replay_headers = await _csrf_headers(replay_client)
        replay_client.cookies.set("refresh_token", old_refresh, path=API)
        replay = await replay_client.post(
            f"{API}/refresh",
            headers=replay_headers,
        )
        assert replay.status_code == 401


@pytest.mark.asyncio
async def test_google_oauth_state_pkce_and_verified_profile(
    auth_client,
    tracked_emails,
    monkeypatch,
):
    from app.api.v1 import auth as auth_routes
    from app.integrations.google_oauth import GoogleProfile

    email = _email()
    tracked_emails.add(email)
    exchanged: list[tuple[str, str]] = []

    async def fake_exchange(code, verifier, settings):
        exchanged.append((code, verifier))
        return GoogleProfile(
            sub=f"google-{uuid4().hex}",
            email=email,
            email_verified=True,
            name="Google Tester",
        )

    monkeypatch.setattr(auth_routes, "exchange_code_for_profile", fake_exchange)
    login = await auth_client.get(f"{API}/google/login", follow_redirects=False)
    assert login.status_code == 302
    query = parse_qs(urlsplit(login.headers["location"]).query)
    state_cookie = auth_client.cookies.get("google_oauth_state")
    verifier_cookie = auth_client.cookies.get("google_code_verifier")
    assert state_cookie and verifier_cookie
    assert query["state"] == [state_cookie]
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"] == [
        base64.urlsafe_b64encode(hashlib.sha256(verifier_cookie.encode()).digest())
        .decode("ascii")
        .rstrip("=")
    ]

    bad_state = await auth_client.get(
        f"{API}/google/callback?code=auth-code&state=wrong",
        follow_redirects=False,
    )
    assert bad_state.status_code == 400
    assert not exchanged

    callback = await auth_client.get(
        f"{API}/google/callback?code=auth-code&state={state_cookie}",
        follow_redirects=False,
    )
    assert callback.status_code == 303
    assert callback.headers["location"] == "http://localhost:5173/drive"
    assert exchanged == [("auth-code", verifier_cookie)]
    profile = await auth_client.get(f"{API}/me")
    assert profile.status_code == 200
    assert profile.json()["email"] == email


@pytest.mark.asyncio
async def test_google_oauth_rejects_unverified_email(auth_client, tracked_emails, monkeypatch):
    from app.api.v1 import auth as auth_routes

    email = _email()
    tracked_emails.add(email)

    async def fake_exchange(code, verifier, settings):
        return await _unverified_profile(email)

    monkeypatch.setattr(auth_routes, "exchange_code_for_profile", fake_exchange)
    await auth_client.get(f"{API}/google/login", follow_redirects=False)
    state = auth_client.cookies.get("google_oauth_state")
    assert state
    callback = await auth_client.get(
        f"{API}/google/callback?code=auth-code&state={state}",
        follow_redirects=False,
    )
    assert callback.status_code == 403
    assert (await auth_client.get(f"{API}/me")).status_code == 401


@pytest.mark.asyncio
async def test_google_oauth_links_verified_email_to_existing_account(
    auth_client,
    tracked_emails,
    monkeypatch,
):
    from app.api.v1 import auth as auth_routes
    from app.integrations.google_oauth import GoogleProfile

    email = _email()
    tracked_emails.add(email)
    original_profile, _ = await _register(auth_client, tracked_emails, email)
    google_sub = f"google-{uuid4().hex}"

    async def fake_exchange(code, verifier, settings):
        return GoogleProfile(
            sub=google_sub,
            email=email,
            email_verified=True,
            name="Linked Google User",
        )

    monkeypatch.setattr(auth_routes, "exchange_code_for_profile", fake_exchange)
    await auth_client.get(f"{API}/google/login", follow_redirects=False)
    state = auth_client.cookies.get("google_oauth_state")
    assert state
    callback = await auth_client.get(
        f"{API}/google/callback?code=auth-code&state={state}",
        follow_redirects=False,
    )
    assert callback.status_code == 303
    profile = await auth_client.get(f"{API}/me")
    assert profile.json()["id"] == original_profile["id"]

    from app.db.session import AsyncSessionFactory
    from app.models.user import User

    async with AsyncSessionFactory() as db:
        user = await db.get(User, UUID(original_profile["id"]))
        assert user is not None
        assert user.oauth_provider == "google"
        assert user.oauth_sub == google_sub


@pytest.mark.asyncio
async def test_google_token_exchange_uses_pkce(monkeypatch, auth_client):
    import app.integrations.google_oauth as google_oauth

    requests = []

    class MockResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class MockAsyncClient:
        def __init__(self, timeout):
            assert timeout == 10

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, data):
            requests.append(("POST", url, data))
            return MockResponse({"access_token": "google-access-token"})

        async def get(self, url, headers):
            requests.append(("GET", url, headers))
            return MockResponse(
                {
                    "sub": "google-sub",
                    "email": "exchange@example.com",
                    "email_verified": True,
                    "name": "Exchange User",
                }
            )

    monkeypatch.setattr(google_oauth.httpx, "AsyncClient", MockAsyncClient)
    from app.core.config import get_settings

    verifier = "pkce-verifier"
    profile = await google_oauth.exchange_code_for_profile(
        "authorization-code",
        verifier,
        get_settings(),
    )

    assert profile.email == "exchange@example.com"
    assert requests[0][0] == "POST"
    assert requests[0][2]["code_verifier"] == verifier
    assert requests[1][0] == "GET"
    assert requests[1][2]["Authorization"] == "Bearer google-access-token"


async def _unverified_profile(email: str):
    from app.integrations.google_oauth import GoogleProfile

    return GoogleProfile(
        sub=f"google-{uuid4().hex}",
        email=email,
        email_verified=False,
        name="Unverified User",
    )
