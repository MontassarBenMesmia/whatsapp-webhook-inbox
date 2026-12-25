"""Process stored events. Run as many workers as you like."""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from psycopg import Connection
from psycopg_pool import ConnectionPool, PoolTimeout

from . import store
from .payload import InvalidPayload, parse

log = logging.getLogger("inbox.worker")
MAX_ATTEMPTS = 5
PURGE_EVERY_SECONDS = 3600


@dataclass(frozen=True)
class Result:
    event_id: int
    state: str
    changed: int = 0


def process_one(
    conn: Connection, event_id: int | None = None, before_commit: Callable[[], None] | None = None
) -> Result | None:
    """Apply one event and mark it finished in the same transaction.

    If the process dies at any point, PostgreSQL rolls everything back and releases the lock,
    so another worker starts the event again from a clean state.
    """
    with conn.transaction():
        claimed = store.claim_event(conn, event_id)
        if claimed is None:
            return None
        claimed_id, body, attempts = claimed
        try:
            with conn.transaction():
                result = _apply(conn, claimed_id, body)
        except (InvalidPayload, psycopg.DataError) as e:
            result = _bury(conn, claimed_id, type(e).__name__)
        except Exception as e:
            # A bug or a passing database problem: step aside so other events keep moving.
            if attempts + 1 >= MAX_ATTEMPTS:
                result = _bury(conn, claimed_id, type(e).__name__)
            else:
                store.retry_event(conn, claimed_id, type(e).__name__, 2**attempts)
                result = Result(claimed_id, "pending")
                log.warning("event %s failed (%s), will retry", claimed_id, type(e).__name__)
        if before_commit:
            before_commit()
        return result


def _apply(conn: Connection, event_id: int, body: bytes) -> Result:
    messages, statuses = parse(body)
    # A fixed order stops two workers from locking the same rows in opposite order.
    changed = sum(store.save_message(conn, m) for m in sorted(messages, key=lambda m: m.id))
    changed += sum(
        store.save_status(conn, s) for s in sorted(statuses, key=lambda s: (s.message_id, s.status))
    )
    state = "processed" if messages or statuses else "ignored"
    store.finish_event(conn, event_id, state)
    return Result(event_id, state, changed)


def _bury(conn: Connection, event_id: int, error: str) -> Result:
    # Only the error type is kept: messages from customers must not reach the logs.
    log.error("event %s set aside (%s)", event_id, error)
    store.finish_event(conn, event_id, "dead", error)
    return Result(event_id, "dead")


def run(pool: ConnectionPool, retention_days: int, idle_seconds: float = 0.2) -> None:
    next_purge = 0.0
    while True:
        try:
            with pool.connection() as conn:
                if time.monotonic() >= next_purge:
                    store.purge_finished(conn, retention_days)
                    next_purge = time.monotonic() + PURGE_EVERY_SECONDS
                    conn.commit()
                worked = process_one(conn)
        except (psycopg.OperationalError, PoolTimeout) as e:
            log.warning("database unavailable (%s)", type(e).__name__)
            worked = None
            time.sleep(1)
        if worked is None:
            time.sleep(idle_seconds)
