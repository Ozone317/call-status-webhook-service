# Call Status Webhook Service

FastAPI + PostgreSQL service that ingests call-status webhooks which may arrive
**duplicated** and **out of order**, and reports the correct current state of any call.

## Quick start (one command)

```bash
docker compose up --build
```

This starts PostgreSQL and the API together; the schema is created automatically on startup.
The API is then at http://localhost:8000 (interactive docs at `/docs`). Postgres is exposed on host port 5455.

## Running tests / local development

Tests run against a real Postgres, so start the database first (the command above also works):

```bash
docker compose up -d db
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pytest            # 37 tests
.venv/bin/uvicorn app.main:app --port 8000   # optional: run the API outside Docker
```
`DATABASE_URL` overrides the connection string (default `postgresql://calls:calls@localhost:5455/calls`).
Note: the tests truncate the `events` and `calls` tables.

## API

| Method | Path | Notes |
|---|---|---|
| POST | `/webhooks/call-events` | Body: `event_id, call_id, status, timestamp (tz-aware), metadata`. Returns 200 `{"result":"accepted"\|"duplicate"}`. Unknown status / naive timestamp → 422. |
| GET | `/calls/{call_id}` | Current state plus full event history (ordered by event time, with `received_at`). 404 if unknown. |
| GET | `/healthz` | Liveness. |

```bash
curl -X POST localhost:8000/webhooks/call-events -H 'content-type: application/json' \
  -d '{"event_id":"evt_1","call_id":"call_xyz","status":"completed","timestamp":"2024-01-15T10:30:00Z","metadata":{}}'
curl localhost:8000/calls/call_xyz
```

## Design

**Arrival order is not truth.** Every event is stored (append-only `events` table);
the `calls` row is derived with a monotonic rule.

- **Lifecycle rank:** `initiated(0) < ringing(1) < in-progress(2) < completed = failed (3, terminal)`.
  The current status is the highest-rank status seen, so a late `in-progress` never
  overwrites `completed`. Ranking (not timestamps) drives the lifecycle, so it is
  robust to provider clock skew.
- **Ties** (same rank): the earliest `(timestamp, event_id)` wins, making the result
  independent of arrival order. If two *different* terminal statuses arrive
  (`completed` vs `failed`), the call is flagged `conflict: true` rather than silently resolved.
- **Duplicates:** `events.event_id` is the primary key; `INSERT ... ON CONFLICT DO NOTHING`
  detects redelivery, skips the state update and returns 200 so the provider stops retrying.
- **Concurrency:** event insert and call upsert run in one transaction; the call update
  is a single `INSERT ... ON CONFLICT DO UPDATE` whose row lock serialises racing events
  for the same call. No read-modify-write window.
- Reads use a REPEATABLE READ snapshot so state and history are consistent.

## Known gaps
- No webhook authentication / signature (HMAC) verification.
- No migration tooling; the schema is a single idempotent `schema.sql` applied at startup.
- A reused `event_id` with a *different* payload is treated as a duplicate and ignored (the first write wins).
- `GET /calls/{id}` returns the full event history with no pagination.
- A `completed` vs `failed` conflict is resolved by earliest timestamp and flagged; a different policy may be wanted in production.
- Tests require a running Postgres (no in-memory fallback).
