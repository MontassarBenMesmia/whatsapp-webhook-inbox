import os
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from inbox import store
from inbox.app import create_app
from inbox.security import sign
from inbox.settings import Settings

BASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://inbox:inbox-local@127.0.0.1:45432/inbox")
SECRET = "test-platform-secret"


@pytest.fixture
def database_url():
    """Give each test its own empty schema."""
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(BASE_URL, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        url = f"{BASE_URL}?options=-csearch_path%3D{schema}"
        with psycopg.connect(url) as conn:
            store.migrate(conn)
        yield url
        admin.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def conn(database_url):
    with psycopg.connect(database_url, autocommit=True) as c:
        yield c


@pytest.fixture
def client(database_url):
    with TestClient(create_app(Settings(database_url, SECRET))) as c:
        yield c


@pytest.fixture
def post(client):
    def send(body: bytes, signature: str | None = None):
        return client.post(
            "/webhook", content=body, headers={"x-360dialog-signature": signature or sign(body, SECRET)}
        )

    return send
