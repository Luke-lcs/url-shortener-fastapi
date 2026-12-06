import asyncio
import unittest
from collections import Counter

from app.links import Destination, Resolver, Unavailable


class Repository:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = []

    async def lookup(self, code):
        self.calls.append(code)
        self.started.set()
        await self.release.wait()
        return Destination("https://example.com/")


class ColdCache:
    async def get(self, _code):
        return None

    async def set(self, _code, _destination, _deadline):
        raise Unavailable("simulated write failure")


class ResolverTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_lookup_survives_cancellation_and_limits_fallback(self):
        repository = Repository()
        metrics = Counter()
        resolver = Resolver(repository, ColdCache(), 1, metrics)
        self.addAsyncCleanup(resolver.close)

        leader = asyncio.create_task(resolver.resolve("same"))
        await asyncio.wait_for(repository.started.wait(), 0.2)
        follower = asyncio.create_task(resolver.resolve("same"))
        await asyncio.sleep(0)

        leader.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await leader
        with self.assertRaises(Unavailable):
            await resolver.resolve("other")

        repository.release.set()
        self.assertEqual(await follower, "https://example.com/")
        self.assertEqual(repository.calls, ["same"])
        self.assertEqual(metrics["shared_waiters"], 1)
        self.assertEqual(metrics["fallback_rejected"], 1)
        self.assertEqual(metrics["cache_write_error"], 1)
