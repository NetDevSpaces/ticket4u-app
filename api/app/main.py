"""ticket4u API (FastAPI).

Contract: GET /healthz, /readyz, /metrics, /version, /api/events; POST /api/orders;
GET /api/orders/{id}; /chaos/{cpu,leak,hang} only when CHAOS_ENABLED=true.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
import uuid
from contextlib import asynccontextmanager

import psycopg
import valkey
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from app import build_flags, config, logs
from app.metrics import LATENCY, ORDERS, REQUESTS
from app.migrate import SCHEMA_VERSION

settings = config.load()
logs.setup(settings.log_level)
log = logging.getLogger("api")
HOSTNAME = socket.gethostname()
QUEUE = "orders"
EVENTS_CACHE_KEY = "cache:events"
# EN: 1.2.0-broken expects a schema version that no migration creates: it never becomes ready.
# FR: 1.2.0-broken attend une version de schéma qu'aucune migration ne crée : il n'est jamais prêt.
REQUIRED_SCHEMA = SCHEMA_VERSION + 1 if build_flags.BROKEN else SCHEMA_VERSION

pool = ConnectionPool(settings.dsn, min_size=1, max_size=10, open=False, timeout=3)
cache = valkey.Valkey(host=settings.cache_host, port=settings.cache_port, socket_timeout=2,
                      socket_connect_timeout=2, decode_responses=True)
_leak: list[bytes] = []


@asynccontextmanager
async def lifespan(_: FastAPI):
    # EN: do not crash if the database is down at start: /readyz reports it instead.
    # FR: pas de plantage si la base est absente au démarrage : /readyz le signale.
    pool.open(wait=False)
    log.info("api started", extra={"version": settings.app_version, "broken": build_flags.BROKEN})
    yield
    log.info("api stopping: finishing in-flight requests")
    pool.close()


app = FastAPI(title="ticket4u API", version=settings.app_version, lifespan=lifespan)


@app.middleware("http")
async def observe(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    route = getattr(request.scope.get("route"), "path", "unmatched")
    REQUESTS.labels(request.method, route, str(response.status_code)).inc()
    LATENCY.labels(request.method, route).observe(elapsed)
    response.headers["X-Served-By"] = HOSTNAME
    if route not in ("/healthz", "/readyz", "/metrics"):
        log.info("request", extra={"method": request.method, "path": request.url.path,
                                   "status": response.status_code, "duration_ms": round(elapsed * 1000, 1)})
    return response


# --- Health / Santé -----------------------------------------------------------
@app.get("/healthz")
def healthz():
    """EN: process only, never the dependencies. FR: le processus seulement, jamais les dépendances."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    checks = {}
    try:
        with pool.connection() as conn:
            row = conn.execute("SELECT max(version) FROM schema_version").fetchone()
        found = row[0] if row and row[0] is not None else 0
        checks["db"] = "ok" if found >= REQUIRED_SCHEMA else f"schema version {REQUIRED_SCHEMA} required, found {found}"
    except Exception as exc:  # noqa: BLE001 - report any failure as not ready
        checks["db"] = f"error: {type(exc).__name__}"
    try:
        cache.ping()
        checks["cache"] = "ok"
    except valkey.exceptions.ValkeyError as exc:
        checks["cache"] = f"error: {type(exc).__name__}"
    ready = all(v == "ok" for v in checks.values())
    return JSONResponse({"status": "ready" if ready else "not ready", "checks": checks},
                        status_code=200 if ready else 503)


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/version")
@app.get("/api/version")  # EN: same answer, reachable through the web proxy. FR: même réponse, via le proxy web.
def version():
    return {"version": settings.app_version, "hostname": HOSTNAME}


# --- Business API / API métier -------------------------------------------------
@app.get("/api/events")
def list_events():
    try:
        cached = cache.get(EVENTS_CACHE_KEY)
        if cached:
            return JSONResponse(json.loads(cached), headers={"X-Cache": "hit"})
    except valkey.exceptions.ValkeyError:
        log.warning("cache unavailable, reading the database")
    with pool.connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT id, artist, city, venue, starts_at, price_cents,
                      capacity - sold AS seats_left FROM events ORDER BY starts_at""").fetchall()
    events = [{**r, "starts_at": r["starts_at"].isoformat()} for r in rows]
    try:
        cache.set(EVENTS_CACHE_KEY, json.dumps(events), ex=5)
    except valkey.exceptions.ValkeyError:
        pass
    return JSONResponse(events, headers={"X-Cache": "miss"})


class OrderIn(BaseModel):
    event_id: int
    quantity: int = Field(ge=1, le=10)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+$")


@app.post("/api/orders", status_code=202)
def create_order(order: OrderIn):
    order_id = str(uuid.uuid4())
    with pool.connection() as conn:
        if conn.execute("SELECT 1 FROM events WHERE id = %s", (order.event_id,)).fetchone() is None:
            raise HTTPException(404, "event not found")
        conn.execute("INSERT INTO orders (id, event_id, quantity, email) VALUES (%s, %s, %s, %s)",
                     (order_id, order.event_id, order.quantity, order.email))
    # EN: the worker issues the tickets. FR: le worker émet les billets.
    cache.lpush(QUEUE, order_id)
    ORDERS.inc()
    log.info("order accepted", extra={"order_id": order_id, "event_id": order.event_id})
    return {"id": order_id, "status": "pending"}


@app.get("/api/orders/{order_id}")
def get_order(order_id: uuid.UUID):
    with pool.connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        row = cur.execute("""SELECT id, event_id, quantity, status, reason, created_at, updated_at
                             FROM orders WHERE id = %s""", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "order not found")
        tickets = [r["code"] for r in cur.execute(
            "SELECT code FROM tickets WHERE order_id = %s ORDER BY code", (order_id,)).fetchall()]
    return {**row, "tickets": tickets}


@app.exception_handler(psycopg.OperationalError)
async def db_down(_: Request, exc: psycopg.OperationalError):
    log.error("database error", extra={"error": str(exc)})
    return JSONResponse({"detail": "database unavailable"}, status_code=503)


# --- Chaos (labs and game days only / labs et game days seulement) ------------
if settings.chaos_enabled:
    log.warning("CHAOS_ENABLED=true: /chaos endpoints are active")

    @app.post("/chaos/cpu")
    def chaos_cpu(seconds: int = 30):
        def burn():
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                pass
        threading.Thread(target=burn, daemon=True).start()
        return {"chaos": "cpu", "seconds": seconds}

    @app.post("/chaos/leak")
    def chaos_leak(mb: int = 50):
        _leak.append(bytearray(mb * 1024 * 1024))
        return {"chaos": "leak", "held_mb": sum(len(b) for b in _leak) // (1024 * 1024)}

    @app.post("/chaos/hang")
    async def chaos_hang(seconds: int = 300):
        # EN: blocks the event loop on purpose: even /healthz stops answering.
        # FR: bloque volontairement la boucle d'événements : même /healthz ne répond plus.
        time.sleep(seconds)
        return {"chaos": "hang", "seconds": seconds}
