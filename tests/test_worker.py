import json
import os
import subprocess
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations

import psycopg
import pytest

from inbox import store, worker
from inbox.demo import id_only_state, webhook_body
from inbox.worker import process_one

T = 1_766_000_000


def save(conn, *bodies):
    return [store.save_event(conn, b) for b in bodies]


def drain(conn):
    results = []
    while (result := process_one(conn)) is not None:
        results.append(result)
    return results


def status(conn, message_id="wamid.1"):
    row = conn.execute("SELECT status FROM message_status WHERE message_id = %s", (message_id,)).fetchone()
    return row and row[0]


def states(conn):
    return [r[0] for r in conn.execute("SELECT state FROM webhook_events ORDER BY id")]


def test_same_message_three_times_is_kept_once(conn):
    save(conn, *[webhook_body("message", "wamid.1", T)] * 3)
    assert [r.changed for r in drain(conn)] == [1, 0, 0]
    assert conn.execute("SELECT count(*) FROM inbound_messages").fetchone()[0] == 1


@pytest.mark.parametrize("order", list(permutations(["sent", "delivered", "read"])))
def test_every_arrival_order_ends_at_read(conn, order):
    at = {"sent": T, "delivered": T + 2, "read": T + 9}
    save(conn, *[webhook_body(s, "wamid.1", at[s]) for s in order])
    drain(conn)
    assert status(conn) == "read"
    assert conn.execute("SELECT count(*) FROM status_history").fetchone()[0] == 3


def test_removing_duplicates_by_message_id_alone_loses_updates():
    """The reason status_history is keyed by (message_id, status)."""
    bodies = [webhook_body(s, "wamid.1", T + i) for i, s in enumerate(["sent", "delivered", "read"])]
    assert id_only_state(bodies) == "sent"


def test_updates_in_the_same_second_still_move_forward(conn):
    save(conn, webhook_body("delivered", "wamid.1", T), webhook_body("sent", "wamid.1", T))
    drain(conn)
    assert status(conn) == "delivered"


@pytest.mark.parametrize("order", list(permutations(["sent", "failed"])))
def test_failed_replaces_sent(conn, order):
    save(conn, *[webhook_body(s, "wamid.1", T) for s in order])
    drain(conn)
    assert status(conn) == "failed"


def test_one_request_can_carry_many_updates(conn):
    body = json.loads(webhook_body("sent", "wamid.1", T))
    statuses = body["entry"][0]["changes"][0]["value"]["statuses"]
    statuses.append({"id": "wamid.2", "status": "read", "timestamp": str(T)})
    save(conn, json.dumps(body).encode())
    drain(conn)
    assert (status(conn), status(conn, "wamid.2")) == ("sent", "read")


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"\xff\xfe",
        b"[" * 100_000,
        json.dumps({"entry": [{"changes": [{"field": "messages", "value": {"messages": [{}]}}]}]}).encode(),
        webhook_body("message", "wamid.1", 10**30),
        webhook_body("message", "wamid.1", T).replace(b"Is my", b"\\u0000"),
    ],
    ids=["text", "array", "bad-utf8", "deep-nesting", "no-id", "huge-time", "null-char"],
)
def test_unreadable_event_is_set_aside_and_the_next_one_still_runs(conn, body):
    save(conn, body, webhook_body("sent", "wamid.ok", T))
    drain(conn)
    assert states(conn) == ["dead", "processed"]


def test_half_valid_event_leaves_nothing_behind(conn):
    body = json.loads(webhook_body("message", "wamid.1", T))
    bad = {"id": "wamid.2", "type": "text", "timestamp": str(T), "text": {"body": "\u0000"}}
    body["entry"][0]["changes"][0]["value"]["messages"].append(bad)
    save(conn, json.dumps(body).encode())
    drain(conn)
    assert states(conn) == ["dead"]
    assert conn.execute("SELECT count(*) FROM inbound_messages").fetchone()[0] == 0


def test_other_webhook_types_are_marked_ignored(conn):
    save(conn, json.dumps({"entry": [{"changes": [{"field": "account_update", "value": {}}]}]}).encode())
    drain(conn)
    assert states(conn) == ["ignored"]


def test_unexpected_error_waits_then_is_set_aside_after_five_tries(conn, monkeypatch):
    def broken(*_):
        raise RuntimeError("private text")

    monkeypatch.setattr(store, "save_message", broken)
    save(conn, webhook_body("message", "wamid.1", T))
    assert process_one(conn).state == "pending"
    assert process_one(conn) is None  # not due yet
    for _ in range(worker.MAX_ATTEMPTS - 1):
        conn.execute("UPDATE webhook_events SET next_attempt_at = now()")
        result = process_one(conn)
    assert result.state == "dead"
    assert conn.execute("SELECT last_error FROM webhook_events").fetchone()[0] == "RuntimeError"

    monkeypatch.undo()
    assert store.requeue_dead(conn) == 1
    assert process_one(conn).changed == 1


def test_eight_workers_apply_each_event_once(conn, database_url):
    bodies = []
    for i in range(40):
        bodies += [webhook_body(s, f"wamid.{i}", T) for s in ("read", "sent", "delivered", "sent")]
        bodies += [webhook_body("message", f"wamid.in.{i}", T)] * 2
    save(conn, *bodies)

    def work(_):
        with psycopg.connect(database_url, autocommit=True) as c:
            return len(drain(c))

    with ThreadPoolExecutor(8) as threads:
        counts = list(threads.map(work, range(8)))

    assert sum(counts) == len(bodies)
    assert {status(conn, f"wamid.{i}") for i in range(40)} == {"read"}
    assert conn.execute("SELECT count(*) FROM inbound_messages").fetchone()[0] == 40


def test_killed_process_loses_nothing(conn, database_url):
    """Kill a real worker process after it wrote its changes but before it committed."""
    save(conn, webhook_body("message", "wamid.1", T))
    script = textwrap.dedent(
        """
        import os, sys, time, psycopg
        from inbox.worker import process_one
        def hang():
            print("applied", flush=True)
            time.sleep(60)
        with psycopg.connect(os.environ["DB"], autocommit=True) as c:
            process_one(c, before_commit=hang)
        """
    )
    child = subprocess.Popen(
        [sys.executable, "-c", script],
        env={**os.environ, "DB": database_url},
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout.readline().strip() == "applied"
    child.kill()
    child.wait()

    # PostgreSQL notices the lost connection a moment later and releases the row.
    for _ in range(100):
        if (result := process_one(conn)) is not None:
            break
        conn.execute("SELECT pg_sleep(0.05)")
    assert result.state == "processed"
    assert result.changed == 1
    assert conn.execute("SELECT count(*) FROM inbound_messages").fetchone()[0] == 1


def test_purge_removes_old_bodies_but_still_blocks_duplicates(conn):
    body = webhook_body("message", "wamid.1", T)
    save(conn, body)
    drain(conn)
    conn.execute("UPDATE webhook_events SET finished_at = now() - interval '31 days'")
    assert store.purge_finished(conn, 30) == 1
    save(conn, body)
    assert process_one(conn).changed == 0


def test_logs_never_contain_message_text(conn, caplog):
    save(conn, webhook_body("message", "wamid.1", T, "my card number").replace(b"my card", b"my card\\u0000"))
    drain(conn)
    assert caplog.text and "card" not in caplog.text
