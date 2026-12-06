import asyncio
import os
from bisect import bisect_left
from collections import Counter
from contextlib import asynccontextmanager, suppress

BUCKETS_MS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100)


def cache_timeout() -> float:
    milliseconds = int(os.getenv("CACHE_TIMEOUT_MS", "20"))
    if not 1 <= milliseconds <= 1000:
        raise ValueError("CACHE_TIMEOUT_MS deve estar entre 1 e 1000")
    return milliseconds / 1000


def observe(metrics: Counter[str], name: str, seconds: float) -> None:
    index = bisect_left(BUCKETS_MS, seconds * 1000)
    bound = BUCKETS_MS[index] if index < len(BUCKETS_MS) else "inf"
    metrics[f"{name}_ms_le_{bound}"] += 1


@asynccontextmanager
async def monitor_event_loop(metrics: Counter[str]):
    async def sample():
        loop = asyncio.get_running_loop()
        interval = 0.05
        while True:
            due = loop.time() + interval
            await asyncio.sleep(interval)
            observe(metrics, "event_loop_lag", max(0, loop.time() - due))

    task = asyncio.create_task(sample())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
