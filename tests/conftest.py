import httpx
import pytest_asyncio

from app.db import create_pool
from app.main import app


@pytest_asyncio.fixture
async def client():
    pool = await create_pool()
    async with pool.connection() as conn:
        await conn.execute("TRUNCATE events, calls")
    app.state.pool = pool
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await pool.close()


def ev(event_id, status, ts, call_id="call_1", **extra):
    return {
        "event_id": event_id,
        "call_id": call_id,
        "status": status,
        "timestamp": f"2024-01-15T10:{ts}Z",
        "metadata": {},
        **extra,
    }
