import os
from pathlib import Path

from psycopg_pool import AsyncConnectionPool

DEFAULT_URL = "postgresql://calls:calls@localhost:5455/calls"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_URL)


async def create_pool() -> AsyncConnectionPool:
    pool = AsyncConnectionPool(database_url(), min_size=1, max_size=10, open=False)
    await pool.open(wait=True)
    async with pool.connection() as conn:
        # Advisory lock so concurrent app instances don't race on DDL.
        await conn.execute("SELECT pg_advisory_xact_lock(727274)")
        await conn.execute(SCHEMA_PATH.read_text())
    return pool
