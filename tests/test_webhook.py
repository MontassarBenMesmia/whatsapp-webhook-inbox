import time

import pytest
from fastapi.testclient import TestClient

from inbox import app as app_module
from inbox.app import create_app
from inbox.demo import webhook_body
from inbox.security import is_authentic, sign
from inbox.settings import Settings

from .conftest import SECRET

BODY = webhook_body("message", "wamid.1", 1_766_000_000)


def stored(conn) -> int:
    return conn.execute("SELECT count(*) FROM webhook_events").fetchone()[0]


def test_signed_request_is_stored_exactly_as_received(post, conn):
    assert post(BODY).status_code == 200
    assert conn.execute("SELECT body, state FROM webhook_events").fetchone() == (BODY, "pending")


def test_signature_matches_a_known_hmac_sha256_vector():
    # RFC 4231, test case 2.
    expected = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
    assert sign(b"what do ya want for nothing?", "Jefe") == expected


def test_missing_signature_is_401(client, conn):
    assert client.post("/webhook", content=BODY).status_code == 401
    assert stored(conn) == 0


@pytest.mark.parametrize(
    "signature", ["0" * 64, "short", sign(BODY, "another-secret"), sign(BODY + b" ", SECRET)]
)
def test_wrong_signature_is_403(post, conn, signature):
    assert post(BODY, signature).status_code == 403
    assert stored(conn) == 0


def test_non_ascii_signature_is_refused_without_an_error():
    assert not is_authentic(BODY, SECRET, "é" * 64)


def test_oversized_body_is_413(post, conn, monkeypatch):
    monkeypatch.setattr(app_module, "MAX_BODY_BYTES", 100)
    assert post(b"x" * 101).status_code == 413
    assert stored(conn) == 0


def test_database_down_is_503_within_five_seconds_so_the_sender_retries():
    down = Settings("postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=1", SECRET)
    with TestClient(create_app(down)) as client:
        started = time.perf_counter()
        response = client.post(
            "/webhook", content=BODY, headers={"x-360dialog-signature": sign(BODY, SECRET)}
        )
        assert response.status_code == 503
        assert time.perf_counter() - started < 5
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503


def test_stuck_database_is_also_503_within_five_seconds(post, conn):
    with conn.transaction():
        conn.execute("LOCK TABLE webhook_events IN ACCESS EXCLUSIVE MODE")
        started = time.perf_counter()
        assert post(BODY).status_code == 503
        assert time.perf_counter() - started < 5
    assert post(BODY).status_code == 200


def test_ready_when_the_database_answers(client):
    assert client.get("/ready").status_code == 200


def test_demo_and_api_docs_are_off_by_default(client):
    for path in ("/", "/docs", "/openapi.json"):
        assert client.get(path).status_code == 404
    assert client.post("/api/scenarios/crash").status_code == 404


def test_responses_carry_security_headers(client):
    headers = client.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in headers["content-security-policy"]


def test_settings_do_not_print_secrets():
    text = repr(Settings("postgresql://user:hunter2@db/x", SECRET))
    assert SECRET not in text and "hunter2" not in text


def test_short_secret_stops_the_service(monkeypatch):
    monkeypatch.setenv("PLATFORM_SECRET", "short")
    with pytest.raises(SystemExit):
        Settings.from_env()
