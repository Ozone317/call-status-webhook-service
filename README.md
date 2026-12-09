# Call Status Webhook Service

FastAPI + PostgreSQL service that ingests call-status webhooks which may arrive
**duplicated** and **out of order**, and reports the correct current state of any call.

## Run

```bash
docker compose up -d db                    # Postgres on localhost:5455
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000 # schema is applied at startup
.venv/bin/pytest                           # tests run against the same DB
```
Or `docker compose up --build` to run both. `DATABASE_URL` overrides the connection string.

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

## Not included (deliberately)
Webhook signature verification (HMAC), migrations tooling (single `schema.sql`), and
handling of a re-used `event_id` with a different payload (treated as a duplicate).
