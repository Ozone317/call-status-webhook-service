import logging

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from .models import (
    STATUS_RANK,
    TERMINAL_RANK,
    CallOut,
    CallStatus,
    EventOut,
    IngestResult,
    WebhookEvent,
)

log = logging.getLogger(__name__)

INSERT_EVENT = """
INSERT INTO events (event_id, call_id, status, event_ts, metadata)
VALUES (%(event_id)s, %(call_id)s, %(status)s, %(ts)s, %(metadata)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# The incoming event "beats" the stored state if it has a higher lifecycle rank,
# or the same rank with an earlier (timestamp, event_id). This is deterministic
# and independent of arrival order.
_BEATS = """(
    EXCLUDED.status_rank > calls.status_rank
    OR (EXCLUDED.status_rank = calls.status_rank
        AND (EXCLUDED.status_ts, EXCLUDED.status_event_id)
            < (calls.status_ts, calls.status_event_id))
)"""

# Single atomic statement: ON CONFLICT DO UPDATE locks the row, so concurrent
# events for one call are serialised with no read-modify-write race.
UPSERT_CALL = f"""
INSERT INTO calls (call_id, status, status_rank, status_event_id, status_ts, last_event_at)
VALUES (%(call_id)s, %(status)s, %(rank)s, %(event_id)s, %(ts)s, %(ts)s)
ON CONFLICT (call_id) DO UPDATE SET
    status          = CASE WHEN {_BEATS} THEN EXCLUDED.status          ELSE calls.status          END,
    status_rank     = CASE WHEN {_BEATS} THEN EXCLUDED.status_rank     ELSE calls.status_rank     END,
    status_event_id = CASE WHEN {_BEATS} THEN EXCLUDED.status_event_id ELSE calls.status_event_id END,
    status_ts       = CASE WHEN {_BEATS} THEN EXCLUDED.status_ts       ELSE calls.status_ts       END,
    last_event_at   = GREATEST(calls.last_event_at, EXCLUDED.last_event_at),
    conflict        = calls.conflict OR (
                          EXCLUDED.status_rank = {TERMINAL_RANK}
                      AND calls.status_rank    = {TERMINAL_RANK}
                      AND EXCLUDED.status <> calls.status),
    updated_at      = now()
"""


async def ingest(pool: AsyncConnectionPool, ev: WebhookEvent) -> IngestResult:
    params = {
        "event_id": ev.event_id,
        "call_id": ev.call_id,
        "status": ev.status.value,
        "rank": STATUS_RANK[ev.status],
        "ts": ev.timestamp,
        "metadata": Jsonb(ev.metadata),
    }
    # Event insert and call upsert commit (or roll back) together.
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(INSERT_EVENT, params)
            if await cur.fetchone() is None:
                log.info("duplicate event %s ignored", ev.event_id)
                return IngestResult(result="duplicate", call_id=ev.call_id)
            await conn.execute(UPSERT_CALL, params)
    return IngestResult(result="accepted", call_id=ev.call_id)


async def get_call(pool: AsyncConnectionPool, call_id: str) -> CallOut | None:
    async with pool.connection() as conn:
        conn.row_factory = dict_row
        # REPEATABLE READ gives the call row and its events one consistent snapshot.
        async with conn.transaction():
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            call = await (
                await conn.execute("SELECT * FROM calls WHERE call_id = %s", (call_id,))
            ).fetchone()
            if call is None:
                return None
            rows = await (
                await conn.execute(
                    "SELECT event_id, status, event_ts, received_at, metadata "
                    "FROM events WHERE call_id = %s ORDER BY event_ts, event_id",
                    (call_id,),
                )
            ).fetchall()
    status = CallStatus(call["status"])
    return CallOut(
        call_id=call["call_id"],
        status=status,
        is_terminal=call["status_rank"] == TERMINAL_RANK,
        status_event_id=call["status_event_id"],
        status_timestamp=call["status_ts"],
        last_event_at=call["last_event_at"],
        conflict=call["conflict"],
        updated_at=call["updated_at"],
        events=[
            EventOut(
                event_id=r["event_id"],
                status=CallStatus(r["status"]),
                timestamp=r["event_ts"],
                received_at=r["received_at"],
                metadata=r["metadata"],
            )
            for r in rows
        ],
    )
