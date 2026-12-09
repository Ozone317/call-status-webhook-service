CREATE TABLE IF NOT EXISTS events (
    event_id    TEXT PRIMARY KEY,
    call_id     TEXT        NOT NULL,
    status      TEXT        NOT NULL,
    event_ts    TIMESTAMPTZ NOT NULL,
    metadata    JSONB       NOT NULL DEFAULT '{}'::jsonb,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_call_ts_idx ON events (call_id, event_ts);

CREATE TABLE IF NOT EXISTS calls (
    call_id         TEXT PRIMARY KEY,
    status          TEXT        NOT NULL,
    status_rank     SMALLINT    NOT NULL,
    status_event_id TEXT        NOT NULL,
    status_ts       TIMESTAMPTZ NOT NULL,
    last_event_at   TIMESTAMPTZ NOT NULL,
    conflict        BOOLEAN     NOT NULL DEFAULT FALSE,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
