import asyncio
import os
from pathlib import Path

import asyncpg


async def migrate() -> None:
    schema = Path(__file__).with_name("001_links.sql").read_text(encoding="utf-8")
    connection = await asyncpg.connect(os.environ["DATABASE_URL"], timeout=10, command_timeout=10)
    try:
        async with connection.transaction():
            await connection.execute("SELECT pg_advisory_xact_lock(612512293)")
            await connection.execute(schema)
    finally:
        await connection.close(timeout=5)


if __name__ == "__main__":
    asyncio.run(migrate())
