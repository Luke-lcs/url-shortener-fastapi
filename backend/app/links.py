import asyncio
import logging
import re
import secrets
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import urlsplit

CODE_PATTERN = re.compile(r"[A-Za-z0-9_-]{4,32}")
logger = logging.getLogger(__name__)


class InvalidLink(ValueError):
    pass


class Conflict(Exception):
    pass


class NotFound(Exception):
    pass


class Unavailable(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Link:
    code: str
    target_url: str
    created_at: datetime
    expires_at: datetime | None = None
    disabled_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Destination:
    target_url: str | None
    expires_at: datetime | None = None


class Repository(Protocol):
    async def insert(self, code: str, target: str, expires_at: datetime | None) -> Link: ...
    async def list(self, after: str, limit: int) -> list[Link]: ...
    async def disable(self, code: str) -> None: ...
    async def lookup(self, code: str) -> Destination: ...


class Cache(Protocol):
    async def get(self, code: str) -> Destination | None: ...
    async def set(self, code: str, destination: Destination, deadline: datetime) -> None: ...
    async def delete(self, code: str) -> None: ...


def valid_code(code: str) -> bool:
    return CODE_PATTERN.fullmatch(code) is not None


class LinkService:
    def __init__(self, repository: Repository, cache: Cache, metrics: Counter[str]):
        self.repository = repository
        self.cache = cache
        self.metrics = metrics

    async def create(self, target: str, code: str, expires_at: datetime | None) -> Link:
        try:
            parsed = urlsplit(target)
            valid_target = (
                parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
            )
            # Accessing .port validates malformed port numbers.
            _ = parsed.port
        except ValueError:
            valid_target = False
        if not valid_target or len(target.encode()) > 4096 or any(ord(ch) < 33 for ch in target):
            raise InvalidLink("target_url deve ser uma URL HTTP(S) absoluta sem credenciais")
        if code and not valid_code(code):
            raise InvalidLink("code deve ter entre 4 e 32 caracteres de URL")
        if expires_at is not None and (
            expires_at.utcoffset() is None or expires_at <= datetime.now(UTC)
        ):
            raise InvalidLink("expires_at deve ter fuso horário e estar no futuro")

        for _ in range(5):
            candidate = code or secrets.token_urlsafe(9)
            try:
                link = await self.repository.insert(candidate, target, expires_at)
            except Conflict:
                if code:
                    raise
                continue
            await self._invalidate(candidate)
            return link
        raise Unavailable("tentativas de gerar código esgotadas")

    async def list(self, after: str, limit: int) -> tuple[list[Link], str | None]:
        if after and not valid_code(after):
            raise InvalidLink("cursor inválido")
        links = await self.repository.list(after, limit + 1)
        return (links[:limit], links[limit - 1].code) if len(links) > limit else (links, None)

    async def disable(self, code: str) -> None:
        if not valid_code(code):
            raise NotFound
        await self.repository.disable(code)
        await self._invalidate(code)

    async def _invalidate(self, code: str) -> None:
        try:
            await self.cache.delete(code)
        except Unavailable:
            self.metrics["cache_invalidation_error"] += 1
            logger.warning("Falha ao invalidar a chave de cache %s", code)


class Resolver:
    def __init__(self, repository: Repository, cache: Cache, limit: int, metrics: Counter[str]):
        self.repository = repository
        self.cache = cache
        self.limit = limit
        self.metrics = metrics
        self._active: dict[str, asyncio.Task[Destination]] = {}
        self._db_in_use = 0
        self._closed = False

    async def resolve(self, code: str) -> str:
        if not valid_code(code):
            raise NotFound
        entry = await self._cached(code)
        if entry is None:
            entry = await asyncio.shield(self._join(code))
        if entry.target_url is None or (
            entry.expires_at is not None and entry.expires_at <= datetime.now(UTC)
        ):
            raise NotFound
        return entry.target_url

    def _join(self, code: str) -> asyncio.Task[Destination]:
        if self._closed:
            raise Unavailable
        task = self._active.get(code)
        if task is not None:
            self.metrics["shared_waiters"] += 1
            return task
        if len(self._active) >= self.limit * 2:
            self.metrics["fallback_rejected"] += 1
            raise Unavailable
        task = asyncio.create_task(self._load(code))
        self._active[code] = task
        task.add_done_callback(lambda completed: self._finish(code, completed))
        return task

    def _finish(self, code: str, task: asyncio.Task[Destination]) -> None:
        if self._active.get(code) is task:
            del self._active[code]
        if not task.cancelled():
            task.exception()  # Observa falhas mesmo se todos os chamadores cancelarem.

    async def _cached(self, code: str) -> Destination | None:
        try:
            entry = await self.cache.get(code)
        except Unavailable:
            self.metrics["cache_error"] += 1
            return None
        self.metrics["cache_hit" if entry is not None else "cache_miss"] += 1
        return entry

    async def _load(self, code: str) -> Destination:
        async with asyncio.timeout(0.1):
            cached = await self._cached(code)
            if cached is not None:
                return cached
            if self._db_in_use >= self.limit:
                self.metrics["fallback_rejected"] += 1
                raise Unavailable
            self._db_in_use += 1
            started = datetime.now(UTC)
            self.metrics["database_lookups"] += 1
            try:
                entry = await self.repository.lookup(code)
            finally:
                self._db_in_use -= 1

        deadline = started + timedelta(seconds=15 if entry.target_url is not None else 2)
        if entry.expires_at is not None:
            deadline = min(deadline, entry.expires_at)
        if deadline > datetime.now(UTC):
            try:
                await self.cache.set(code, entry, deadline)
            except Unavailable:
                self.metrics["cache_write_error"] += 1
        return entry

    async def close(self) -> None:
        self._closed = True
        tasks = tuple(self._active.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
