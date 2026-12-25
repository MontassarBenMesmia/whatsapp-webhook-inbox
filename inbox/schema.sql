-- Every accepted request, stored byte for byte before we answer 200.
CREATE TABLE IF NOT EXISTS webhook_events (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    body            BYTEA NOT NULL,
    state           TEXT NOT NULL DEFAULT 'pending'
                    CHECK (state IN ('pending', 'processed', 'ignored', 'dead')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT,
    received_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS webhook_events_pending
    ON webhook_events (next_attempt_at, id) WHERE state = 'pending';
CREATE INDEX IF NOT EXISTS webhook_events_finished
    ON webhook_events (finished_at) WHERE state IN ('processed', 'ignored');

CREATE TABLE IF NOT EXISTS inbound_messages (
    message_id  TEXT PRIMARY KEY,
    sender      TEXT,
    type        TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    content     JSONB NOT NULL
);

-- sent, delivered and read share one message id, so the key needs both columns.
CREATE TABLE IF NOT EXISTS status_history (
    message_id  TEXT NOT NULL,
    status      TEXT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (message_id, status)
);

CREATE TABLE IF NOT EXISTS message_status (
    message_id  TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    rank        SMALLINT NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL
);
