"""HTTP side: check the signature, store the bytes, answer. Nothing else happens here."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool, PoolTimeout

from . import demo, store
from .security import is_authentic
from .settings import Settings

log = logging.getLogger("inbox.app")
MAX_BODY_BYTES = 3 * 1024 * 1024
WEB = Path(__file__).parent.parent / "web" / "out"
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # The exported Next.js page starts itself with inline scripts, hence 'unsafe-inline'.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
}


def _limit_waiting(conn: psycopg.Connection) -> None:
    conn.execute("SET statement_timeout = '2s'")
    conn.commit()


def create_app(settings: Settings) -> FastAPI:
    # 2 s to get a connection plus 2 s to write stays inside 360Dialog's 5-second limit,
    # whether the database is down or only stuck.
    pool = ConnectionPool(
        settings.database_url, min_size=2, max_size=20, timeout=2, open=False, configure=_limit_waiting
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(pool.open)
        yield
        await run_in_threadpool(pool.close)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    def save(body: bytes) -> None:
        with pool.connection() as conn:
            store.save_event(conn, body)

    @app.post("/webhook")
    async def webhook(request: Request) -> dict[str, str]:
        signature = request.headers.get("x-360dialog-signature")
        if not signature:
            raise HTTPException(401, "Missing signature")
        body = await read_limited(request)
        if not is_authentic(body, settings.platform_secret, signature):
            raise HTTPException(403, "Invalid signature")
        try:
            await run_in_threadpool(save, body)
        except (psycopg.OperationalError, PoolTimeout) as e:
            # Not stored, so do not say 200: the sender will retry.
            log.error("could not store event (%s)", type(e).__name__)
            raise HTTPException(503, "Try again later") from None
        return {"status": "stored"}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        try:
            with pool.connection() as conn:
                conn.execute("SELECT 1 FROM webhook_events LIMIT 1")
        except (psycopg.Error, PoolTimeout):
            raise HTTPException(503, "Database unavailable") from None
        return {"status": "ready"}

    if settings.demo_mode:
        app.include_router(demo.router(settings))
        if WEB.is_dir():
            app.mount("/", StaticFiles(directory=WEB, html=True))
    return app


async def read_limited(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(413, "Body too large")
    return bytes(body)


def from_env() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    return create_app(Settings.from_env())
