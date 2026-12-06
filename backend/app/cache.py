import asyncio
import json
from collections import Counter
from datetime import datetime
from time import perf_counter

from valkey.asyncio import Valkey
from valkey.exceptions import TimeoutError as ValkeyTimeout
from valkey.exceptions import ValkeyError

from .links import Destination, Unavailable
from .monitoring import observe


class ValkeyCache:
    def __init__(self, client: Valkey, timeout: float, metrics: Counter[str]):
        self.client = client
        self.timeout = timeout
        self.metrics = metrics

    @staticmethod
    def _key(code: str) -> str:
        return f"shortener:v1:link:{code}"

    async def get(self, code: str) -> Destination | None:
        started = perf_counter()
        try:
            async with asyncio.timeout(self.timeout):
                value = await self.client.get(self._key(code))
            if value is None:
                return None
            target, expiration = json.loads(value)
            return Destination(target, datetime.fromisoformat(expiration) if expiration else None)
        except (ValkeyTimeout, TimeoutError) as exc:
            self.metrics["cache_get_timeout"] += 1
            raise Unavailable("prazo de leitura do cache excedido") from exc
        except (ValkeyError, ValueError, TypeError) as exc:
            self.metrics["cache_get_other_error"] += 1
            raise Unavailable("leitura do cache indisponível") from exc
        finally:
            observe(self.metrics, "cache_get", perf_counter() - started)

    async def set(self, code: str, destination: Destination, deadline: datetime) -> None:
        value = json.dumps([
            destination.target_url,
            destination.expires_at.isoformat() if destination.expires_at else None,
        ])
        try:
            async with asyncio.timeout(self.timeout):
                await self.client.set(self._key(code), value, pxat=int(deadline.timestamp() * 1000))
        except (ValkeyError, TimeoutError) as exc:
            raise Unavailable("gravação do cache indisponível") from exc

    async def delete(self, code: str) -> None:
        try:
            async with asyncio.timeout(self.timeout):
                await self.client.delete(self._key(code))
        except (ValkeyError, TimeoutError) as exc:
            raise Unavailable("invalidação do cache indisponível") from exc
