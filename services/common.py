"""Shared plumbing for the test services: JSON logs, metrics, tracing ids and faults."""
import asyncio
import contextvars
import json
import logging
import os
import random
import sys
import time
import traceback
import uuid
from datetime import UTC, datetime

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

SERVICE = os.environ.get("SERVICE_NAME", "unknown")
trace_id = contextvars.ContextVar("trace_id", default="-")

REQUESTS = Counter("http_requests_total", "Requests served", ["route", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds", "Request duration", ["route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 5),
)
DEPENDENCY_UP = Gauge("dependency_up", "1 if the dependency answers a probe", ["dependency"])


def log(level: str, message: str, **fields) -> None:
    """Write one JSON log line to stdout, where Docker (and then Alloy) picks it up."""
    record = {
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "level": level, "service": SERVICE, "trace_id": trace_id.get(), "message": message,
    }
    record.update({k: v for k, v in fields.items() if v is not None})
    print(json.dumps(record, default=str), file=sys.stdout, flush=True)


class JsonHandler(logging.Handler):
    """Send library logs (psycopg pool, uvicorn) through the same JSON format."""

    def __init__(self, peers: dict[str, str]):
        super().__init__(logging.WARNING)
        self.peers = peers

    def emit(self, record: logging.LogRecord) -> None:
        peer = next((p for prefix, p in self.peers.items() if record.name.startswith(prefix)), None)
        log(record.levelname.lower(), record.getMessage(), logger=record.name, peer=peer)


class Faults:
    """The single fault this service currently has, if any. Set over HTTP by lab/inject.py."""

    def __init__(self):
        self.active: dict = {}

    def get(self, kind: str) -> dict | None:
        fault = self.active
        if fault.get("type") == kind and random.random() < fault.get("rate", 1.0):
            return fault
        return None


faults = Faults()


class UpstreamError(Exception):
    """A dependency failed. Already logged where it happened."""


def create_app(lifespan=None, library_peers: dict[str, str] | None = None) -> FastAPI:
    logging.basicConfig(handlers=[JsonHandler(library_peers or {})], force=True)
    app = FastAPI(title=SERVICE, lifespan=lifespan)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        if request.url.path in ("/metrics", "/health", "/_fault"):
            return await call_next(request)
        trace_id.set(request.headers.get("x-trace-id") or uuid.uuid4().hex[:16])
        started = time.perf_counter()
        try:
            if fault := faults.get("latency"):
                await asyncio.sleep(fault["seconds"] * random.uniform(0.85, 1.15))
            response = await call_next(request)
        except UpstreamError as exc:
            response = JSONResponse({"error": str(exc)}, status_code=502)
        except Exception as exc:
            log("error", f"Unhandled {type(exc).__name__}: {exc}",
                stack=traceback.format_exc(limit=-2), route=request.url.path)
            response = JSONResponse({"error": "internal error"}, status_code=500)
        elapsed = time.perf_counter() - started
        route = getattr(request.scope.get("route"), "path", "unmatched")
        REQUESTS.labels(route, response.status_code).inc()
        LATENCY.labels(route).observe(elapsed)
        level = "info" if response.status_code < 400 else "warning"
        log(level, f"{request.method} {request.url.path} -> {response.status_code}",
            status=response.status_code, duration_ms=round(elapsed * 1000, 1))
        return response

    @app.get("/health")
    async def health():
        return {"service": SERVICE, "status": "ok"}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    if os.environ.get("FAULTS_ENABLED") == "1":
        @app.post("/_fault")
        async def set_fault(request: Request):
            faults.active = await request.json()
            return faults.active

        @app.delete("/_fault")
        async def clear_fault():
            faults.active = {}
            return {}

    return app


async def call(client: httpx.AsyncClient, peer: str, method: str, path: str, **kwargs):
    """Call another service. Log what went wrong and who we were calling."""
    try:
        response = await client.request(
            method, f"http://{peer}:8000{path}", headers={"x-trace-id": trace_id.get()}, **kwargs)
    except httpx.TimeoutException as exc:
        log("error", f"Request to {peer} timed out after {client.timeout.read}s", peer=peer,
            error=type(exc).__name__)
        raise UpstreamError(f"{peer} timed out") from exc
    except httpx.TransportError as exc:
        log("error", f"Could not connect to {peer}: {exc}", peer=peer, error=type(exc).__name__)
        raise UpstreamError(f"{peer} unreachable") from exc
    if response.status_code >= 500:
        log("error", f"Upstream {peer} responded {response.status_code}", peer=peer,
            status=response.status_code)
        raise UpstreamError(f"{peer} failed")
    if response.status_code >= 400:
        raise HTTPException(response.status_code, response.json().get("detail"))
    return response.json()


async def probe_forever(dependency: str, check) -> None:
    """Probe a datastore every 3 seconds and export the answer as a metric."""
    while True:
        try:
            await asyncio.wait_for(check(), 1.5)
            DEPENDENCY_UP.labels(dependency).set(1)
        except Exception:
            DEPENDENCY_UP.labels(dependency).set(0)
        await asyncio.sleep(3)
