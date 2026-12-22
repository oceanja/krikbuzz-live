"""Postgres connection pool (asyncpg). Raw SQL on purpose: the locking and
uniqueness rules that make predictions safe are easiest to read as SQL."""
from __future__ import annotations

import json
from pathlib import Path

import asyncpg

SCHEMA = Path(__file__).with_name("schema.sql")


async def _init_conn(conn: asyncpg.Connection) -> None:
    for t in ("json", "jsonb"):
        await conn.set_type_codec(t, encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(dsn: str, min_size: int = 2, max_size: int = 15) -> asyncpg.Pool:
    # statement_cache_size=0 keeps us compatible with transaction-mode poolers (Supabase/PgBouncer).
    return await asyncpg.create_pool(
        dsn, min_size=min_size, max_size=max_size, init=_init_conn,
        statement_cache_size=0, command_timeout=10,
    )


async def apply_schema(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        # Serialize schema setup if two instances boot at once.
        await conn.execute("SELECT pg_advisory_lock(424242)")
        try:
            await conn.execute(SCHEMA.read_text())
        finally:
            await conn.execute("SELECT pg_advisory_unlock(424242)")
