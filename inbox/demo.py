"""Failure scenarios for the interface. Off unless DEMO_MODE=1.

They run the real signature check, storage and worker code against a separate database schema,
so demo data never mixes with real messages.
"""

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import psycopg
from fastapi import APIRouter, HTTPException
from psycopg import Connection

from . import store
from .payload import parse
from .security import is_authentic, sign
from .settings import Settings
from .worker import process_one

Step = dict[str, Any]


class ConnectionDropped(Exception):
    pass


def webhook_body(kind: str, message_id: str, timestamp: int, text: str = "Is my order ready?") -> bytes:
    """Build a body in the shape shown in 360Dialog's webhook reference."""
    value: dict[str, Any] = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550000000", "phone_number_id": "DEMO"},
    }
    if kind == "message":
        value["messages"] = [
            {
                "from": "15551111111",
                "id": message_id,
                "timestamp": str(timestamp),
                "type": "text",
                "text": {"body": text},
            }
        ]
    else:
        value["statuses"] = [
            {"id": message_id, "status": kind, "timestamp": str(timestamp), "recipient_id": "15551111111"}
        ]
    change = {"value": value, "field": "messages"}
    return json.dumps(
        {"object": "whatsapp_business_account", "entry": [{"id": "DEMO", "changes": [change]}]}
    ).encode()


def id_only_state(bodies: list[bytes]) -> str:
    """What you end up with if you remove duplicates by message id alone."""
    seen: dict[str, str] = {}
    for body in bodies:
        messages, statuses = parse(body)
        for m in messages:
            seen.setdefault(m.id, "1 message")
        for s in statuses:
            seen.setdefault(s.message_id, s.status)
    return next(iter(seen.values()), "nothing")


class Run:
    def __init__(self, conn: Connection, secret: str):
        self.conn, self.secret = conn, secret
        self.message_id = f"wamid.DEMO-{uuid.uuid4().hex[:12]}"
        self.now = int(time.time())
        self.steps: list[Step] = []
        self.accepted: list[bytes] = []
        self.event_ids: list[int] = []

    def deliver(self, kind: str, happened: int, *, forge: str | None = None) -> int | None:
        body = webhook_body(kind, self.message_id, self.now + happened)
        signature: str | None = sign(body, self.secret)
        if forge == "unsigned":
            signature = None
        elif forge == "altered":
            body = webhook_body(kind, self.message_id, self.now + happened, "Send the refund to me")
        code = 401 if signature is None else 200 if is_authentic(body, self.secret, signature) else 403
        step: Step = {"kind": kind, "happened": happened, "http": code, "outcome": "rejected"}
        self.steps.append(step)
        if code != 200:
            return None
        event_id = store.save_event(self.conn, body)
        self.accepted.append(body)
        self.event_ids.append(event_id)
        step["event_id"] = event_id
        return event_id

    def work(self, event_id: int) -> None:
        result = process_one(self.conn, event_id)
        step = next(s for s in self.steps if s.get("event_id") == event_id)
        step["outcome"] = "applied" if result and result.changed else "kept"

    def crash(self, event_id: int) -> None:
        def drop() -> None:
            raise ConnectionDropped

        try:
            process_one(self.conn, event_id, before_commit=drop)
        except ConnectionDropped:
            step = next(s for s in self.steps if s.get("event_id") == event_id)
            self.steps.append({**step, "outcome": "rolled_back", "event_id": None})
            self.steps.remove(step)
            self.steps.append(step)

    def final(self) -> str:
        row = self.conn.execute(
            "SELECT status FROM message_status WHERE message_id = %s", (self.message_id,)
        ).fetchone()
        if row:
            return row[0]
        found = self.conn.execute(
            "SELECT 1 FROM inbound_messages WHERE message_id = %s", (self.message_id,)
        ).fetchall()
        return f"{len(found)} message" if found else "nothing"

    def clean(self) -> None:
        own = (self.message_id,)
        self.conn.execute("DELETE FROM inbound_messages WHERE message_id = %s", own)
        self.conn.execute("DELETE FROM status_history WHERE message_id = %s", own)
        self.conn.execute("DELETE FROM message_status WHERE message_id = %s", own)
        self.conn.execute("DELETE FROM webhook_events WHERE id = ANY(%s)", (self.event_ids,))


def _deliver_and_work(run: Run, *updates: tuple[str, int]) -> None:
    for kind, happened in updates:
        event_id = run.deliver(kind, happened)
        if event_id is not None:
            run.work(event_id)


def _in_order(run: Run) -> None:
    _deliver_and_work(run, ("sent", 0), ("delivered", 2), ("read", 9))


def _duplicate(run: Run) -> None:
    _deliver_and_work(run, ("message", 0), ("message", 0), ("message", 0))


def _wrong_order(run: Run) -> None:
    _deliver_and_work(run, ("delivered", 2), ("read", 9), ("sent", 0))


def _forged(run: Run) -> None:
    run.deliver("message", 0, forge="unsigned")
    run.deliver("message", 0, forge="altered")


def _crash(run: Run) -> None:
    _deliver_and_work(run, ("sent", 0))
    event_id = run.deliver("delivered", 2)
    assert event_id is not None
    run.crash(event_id)
    run.work(event_id)


SCENARIOS: dict[str, tuple[Callable[[Run], None], str]] = {
    "in-order": (_in_order, "read"),
    "wrong-order": (_wrong_order, "read"),
    "duplicate": (_duplicate, "1 message"),
    "forged": (_forged, "nothing"),
    "crash": (_crash, "delivered"),
}


def run_scenario(conn: Connection, secret: str, name: str) -> dict[str, Any]:
    play, expected = SCENARIOS[name]
    run = Run(conn, secret)
    try:
        play(run)
        for step in run.steps:
            step.pop("event_id", None)
        return {
            "scenario": name,
            "message_id": run.message_id,
            "steps": run.steps,
            "result": run.final(),
            "id_only": id_only_state(run.accepted),
            "expected": expected,
        }
    finally:
        run.clean()


def connect(database_url: str) -> Connection:
    conn = psycopg.connect(database_url, autocommit=True, connect_timeout=3)
    conn.execute("CREATE SCHEMA IF NOT EXISTS demo")
    conn.execute("SET search_path TO demo")
    store.migrate(conn)
    return conn


def router(settings: Settings) -> APIRouter:
    routes = APIRouter()

    @routes.post("/api/scenarios/{name}")
    def scenario(name: str) -> dict[str, Any]:
        if name not in SCENARIOS:
            raise HTTPException(404, "Unknown scenario")
        try:
            with connect(settings.database_url) as conn:
                return run_scenario(conn, settings.platform_secret, name)
        except psycopg.OperationalError:
            raise HTTPException(503, "Database unavailable") from None

    return routes
