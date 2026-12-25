"""All SQL lives here. Every value is passed as a parameter."""

from pathlib import Path

from psycopg import Connection
from psycopg.types.json import Jsonb

from .payload import STATUS_RANK, Message, Status

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")


def migrate(conn: Connection) -> None:
    # The lock stops two starting processes from creating the same tables at once.
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(360)")
        conn.execute(SCHEMA)


def save_event(conn: Connection, body: bytes) -> int:
    row = conn.execute("INSERT INTO webhook_events (body) VALUES (%s) RETURNING id", (body,)).fetchone()
    assert row is not None  # INSERT ... RETURNING always gives a row
    return row[0]


def claim_event(conn: Connection, event_id: int | None = None) -> tuple[int, bytes, int] | None:
    """Lock one due event. The lock lasts until the caller's transaction ends."""
    return conn.execute(
        """
        SELECT id, body, attempts FROM webhook_events
        WHERE state = 'pending' AND next_attempt_at <= now()
          AND (%(id)s::bigint IS NULL OR id = %(id)s)
        ORDER BY next_attempt_at, id
        LIMIT 1
        FOR UPDATE SKIP LOCKED
        """,
        {"id": event_id},
    ).fetchone()


def finish_event(conn: Connection, event_id: int, state: str, error: str | None = None) -> None:
    conn.execute(
        "UPDATE webhook_events SET state = %s, last_error = %s, finished_at = now() WHERE id = %s",
        (state, error, event_id),
    )


def retry_event(conn: Connection, event_id: int, error: str, delay_seconds: int) -> None:
    conn.execute(
        """
        UPDATE webhook_events
        SET attempts = attempts + 1, last_error = %s,
            next_attempt_at = now() + make_interval(secs => %s)
        WHERE id = %s
        """,
        (error, delay_seconds, event_id),
    )


def save_message(conn: Connection, m: Message) -> bool:
    """Return False if this message was already stored."""
    return (
        conn.execute(
            """
            INSERT INTO inbound_messages (message_id, sender, type, occurred_at, content)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING
            """,
            (m.id, m.sender, m.type, m.occurred_at, Jsonb(m.content)),
        ).rowcount
        == 1
    )


def save_status(conn: Connection, s: Status) -> bool:
    """Return True only if this update moved the message forward."""
    conn.execute(
        """
        INSERT INTO status_history (message_id, status, occurred_at)
        VALUES (%s, %s, %s) ON CONFLICT DO NOTHING
        """,
        (s.message_id, s.status, s.occurred_at),
    )
    return (
        conn.execute(
            """
            INSERT INTO message_status AS current (message_id, status, rank, occurred_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (message_id) DO UPDATE
            SET status = EXCLUDED.status, rank = EXCLUDED.rank, occurred_at = EXCLUDED.occurred_at
            WHERE EXCLUDED.rank > current.rank
            """,
            (s.message_id, s.status, STATUS_RANK[s.status], s.occurred_at),
        ).rowcount
        == 1
    )


def purge_finished(conn: Connection, days: int) -> int:
    """Drop old raw bodies. Duplicate protection lives in the other tables, so it survives."""
    return conn.execute(
        """
        DELETE FROM webhook_events
        WHERE state IN ('processed', 'ignored') AND finished_at < now() - make_interval(days => %s)
        """,
        (days,),
    ).rowcount


def requeue_dead(conn: Connection) -> int:
    return conn.execute(
        """
        UPDATE webhook_events
        SET state = 'pending', attempts = 0, next_attempt_at = now(), finished_at = NULL
        WHERE state = 'dead'
        """
    ).rowcount
