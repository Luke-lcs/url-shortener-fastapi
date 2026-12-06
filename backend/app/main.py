from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime
from hmac import compare_digest
from os import getpid
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict
from valkey.asyncio import Valkey
from valkey.backoff import NoBackoff
from valkey.asyncio.retry import Retry

from .cache import ValkeyCache
from .config import Settings
from .links import Conflict, InvalidLink, Link, LinkService, NotFound, Resolver, Unavailable
from .monitoring import cache_timeout, monitor_event_loop
from .postgres import PostgresRepository

NO_STORE = {"Cache-Control": "no-store"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings.from_env()
    timeout = cache_timeout()
    async with asyncpg.create_pool(
        settings.database_url, min_size=1, max_size=settings.pool_size,
        timeout=5, command_timeout=2,
    ) as pool:
        async with Valkey.from_url(
            settings.valkey_url, socket_timeout=timeout, socket_connect_timeout=0.25,
            max_connections=128, retry=Retry(NoBackoff(), 0),
        ) as client:
            await client.ping()
            metrics: Counter[str] = Counter()
            cache = ValkeyCache(client, timeout, metrics)
            repository = PostgresRepository(pool)
            app.state.metrics = metrics
            app.state.token = settings.admin_token.encode()
            app.state.service = LinkService(repository, cache, metrics)
            app.state.resolver = Resolver(repository, cache, settings.fallback_limit, metrics)
            async with monitor_event_loop(metrics):
                try:
                    yield
                finally:
                    await app.state.resolver.close()


app = FastAPI(title="Encurtador de URLs", lifespan=lifespan)


class Unauthorized(Exception):
    pass


async def require_token(
    request: Request, authorization: Annotated[str, Header()] = "",
) -> None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(token.encode(), request.app.state.token):
        raise Unauthorized


management = APIRouter(prefix="/api/v1", dependencies=[Depends(require_token)])


class CreateLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_url: str
    code: str = ""
    expires_at: datetime | None = None


class LinkPage(BaseModel):
    items: list[Link]
    next_after: str | None = None


@app.get("/healthz", status_code=204)
async def health() -> Response:
    return Response(status_code=204)


@app.api_route("/r/{code}", methods=["GET", "HEAD"], response_class=RedirectResponse)
async def redirect(code: str, request: Request) -> Response:
    try:
        target = await request.app.state.resolver.resolve(code)
    except NotFound:
        return Response(status_code=404, headers=NO_STORE)
    except (Unavailable, TimeoutError):
        return Response(status_code=503, headers=NO_STORE)
    return RedirectResponse(target, status_code=302, headers=NO_STORE)


@management.post("/links", status_code=201, response_model_exclude_none=True)
async def create_link(input: CreateLink, request: Request, response: Response) -> Link:
    link = await request.app.state.service.create(input.target_url, input.code, input.expires_at)
    response.headers.update(NO_STORE)
    response.headers["Location"] = f"/r/{link.code}"
    return link


@management.get("/links", response_model_exclude_none=True)
async def list_links(
    request: Request, response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50, after: str = "",
) -> LinkPage:
    items, cursor = await request.app.state.service.list(after, limit)
    response.headers.update(NO_STORE)
    return LinkPage(items=items, next_after=cursor)


@management.delete("/links/{code}", status_code=204)
async def disable_link(code: str, request: Request) -> Response:
    await request.app.state.service.disable(code)
    return Response(status_code=204, headers=NO_STORE)


@app.get("/metrics", dependencies=[Depends(require_token)])
async def metrics(request: Request) -> JSONResponse:
    return JSONResponse({**request.app.state.metrics, "worker_pid": getpid()}, headers=NO_STORE)


def error_response(status: int, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers={**NO_STORE, **(headers or {})})


@app.exception_handler(Unauthorized)
async def authentication_error(_request: Request, _error: Unauthorized) -> JSONResponse:
    return error_response(401, "authentication required", {"WWW-Authenticate": "Bearer"})


@app.exception_handler(RequestValidationError)
async def validation_error(_request: Request, _error: RequestValidationError) -> JSONResponse:
    return error_response(400, "parâmetros ou JSON inválidos")


@app.exception_handler(InvalidLink)
async def invalid_link(_request: Request, error: InvalidLink) -> JSONResponse:
    return error_response(400, str(error))


@app.exception_handler(Conflict)
async def conflict(_request: Request, _error: Conflict) -> JSONResponse:
    return error_response(409, "code already exists")


@app.exception_handler(NotFound)
async def link_not_found(_request: Request, _error: NotFound) -> JSONResponse:
    return error_response(404, "link not found")


@app.exception_handler(Unavailable)
async def unavailable(_request: Request, _error: Unavailable) -> JSONResponse:
    return error_response(503, "operation temporarily unavailable")


app.include_router(management)
