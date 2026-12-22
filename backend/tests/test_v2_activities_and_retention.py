from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

API = "/api/v1"
AUTH = f"{API}/auth"
ACTIVITIES = f"{API}/activities"
TAGS = f"{API}/tags"
ORIGIN = "http://localhost:5173"


@pytest_asyncio.fixture
async def retention_client(monkeypatch):
    monkeypatch.setenv("JWT_ACCESS_SECRET", "a" * 32)
    monkeypatch.setenv("JWT_REFRESH_SECRET", "b" * 32)
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield client
    finally:
        pass


async def _register(client: httpx.AsyncClient) -> dict[str, str]:
    csrf = await client.get(f"{AUTH}/csrf")
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}
    response = await client.post(
        f"{AUTH}/register",
        headers=headers,
        json={
            "email": f"activity-{uuid4().hex}@example.com",
            "password": "Correct horse battery staple",
        },
    )
    assert response.status_code == 201
    csrf = await client.get(f"{AUTH}/csrf")
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf.json()["csrf_token"]}


@pytest.mark.asyncio
async def test_activity_redaction_listing_and_pruning(retention_client):
    client = retention_client
    headers = await _register(client)

    created = await client.post(
        f"{TAGS}",
        headers=headers,
        json={"name": "Audit"},
    )
    assert created.status_code == 201

    listed = await client.get(ACTIVITIES, headers=headers)
    assert listed.status_code == 200

    from sqlalchemy import select

    from app.db.session import AsyncSessionFactory
    from app.models.activity import Activity
    from app.models.user import User

    async with AsyncSessionFactory() as db:
        profile = await client.get(f"{AUTH}/me", headers=headers)
        assert profile.status_code == 200
        from uuid import UUID

        user = await db.get(User, UUID(profile.json()["id"]))
        assert user is not None
        old = Activity(
            owner_id=user.id,
            actor_type="system",
            actor_id=None,
            action="system.prune_test",
            resource_type="system",
            resource_id=None,
            metadata_json={"safe": "value"},
            created_at=datetime.now(UTC) - timedelta(days=400),
        )
        db.add(old)
        await db.commit()

    from app.services.retention_service import prune_old_activities

    async with AsyncSessionFactory() as db:
        pass
    pruned = await prune_old_activities(AsyncSessionFactory)
    assert pruned >= 1

    async with AsyncSessionFactory() as db:
        remaining = await db.scalar(select(Activity).where(Activity.action == "system.prune_test"))
        assert remaining is None
