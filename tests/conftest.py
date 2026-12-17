import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.main import app
from app.migrate import migrate


@pytest.fixture(scope="session")
def database_url():
    """Isolate each test run, even when Compose is already serving real requests."""
    url = os.environ["DATABASE_URL"]
    schema = f"test_{uuid4().hex}"
    name = sql.Identifier(schema)
    with psycopg.connect(url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            isolated = make_conninfo(
                url, options=f"-c search_path={schema}", application_name=schema
            )
            migrate(isolated)
            yield isolated
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


@pytest.fixture
def client(database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(app) as client:
        yield client


@pytest.fixture
def wallet(client):
    def create(balance=0):
        response = client.post("/users", json={"name": "Test"})
        assert response.status_code == 201
        user = response.json()
        assert user["wallet"]["user_id"] == user["id"]
        assert user["wallet"]["balance"] == 0
        wallet_id = user["wallet"]["id"]
        if balance:
            result = client.post(f"/wallets/{wallet_id}/deposits", json={"amount": balance})
            assert result.status_code == 201
        return wallet_id

    return create
