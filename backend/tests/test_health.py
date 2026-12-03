import httpx


async def test_health_checks_database_connection(monkeypatch) -> None:
    monkeypatch.setenv("JWT_ACCESS_SECRET", "a" * 32)
    monkeypatch.setenv("JWT_REFRESH_SECRET", "b" * 32)

    from app.db.session import get_db
    from app.main import app

    class FakeSession:
        async def execute(self, statement) -> None:
            assert str(statement) == "SELECT 1"

    async def override_get_db():
        yield FakeSession()

    app.dependency_overrides[get_db] = override_get_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}
