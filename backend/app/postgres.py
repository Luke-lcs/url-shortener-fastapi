from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

import asyncpg

from .links import Conflict, Destination, Link, NotFound, Unavailable


class PostgresRepository:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[asyncpg.Connection]:
        try:
            async with self.pool.acquire(timeout=1) as connection:
                yield connection
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
            raise Unavailable("PostgreSQL indisponível") from exc

    async def insert(self, code: str, target: str, expires_at: datetime | None) -> Link:
        async with self._connection() as connection:
            row = await connection.fetchrow(
                """INSERT INTO links (code, target_url, expires_at)
                   VALUES ($1, $2, $3) ON CONFLICT (code) DO NOTHING
                   RETURNING code, target_url, created_at, expires_at, disabled_at""",
                code, target, expires_at,
            )
        if row is None:
            raise Conflict
        return Link(**dict(row))

    async def list(self, after: str, limit: int) -> list[Link]:
        async with self._connection() as connection:
            rows = await connection.fetch(
                """SELECT code, target_url, created_at, expires_at, disabled_at FROM links
                   WHERE code > $1 ORDER BY code LIMIT $2""",
                after, limit,
            )
        return [Link(**dict(row)) for row in rows]

    async def disable(self, code: str) -> None:
        async with self._connection() as connection:
            row = await connection.fetchrow(
                """UPDATE links SET disabled_at = COALESCE(disabled_at, now())
                   WHERE code = $1 RETURNING code""",
                code,
            )
        if row is None:
            raise NotFound

    async def lookup(self, code: str) -> Destination:
        async with self._connection() as connection:
            row = await connection.fetchrow(
                """SELECT target_url, expires_at FROM links WHERE code = $1
                   AND disabled_at IS NULL AND (expires_at IS NULL OR expires_at > now())""",
                code,
            )
        return Destination(**dict(row)) if row is not None else Destination(None)
