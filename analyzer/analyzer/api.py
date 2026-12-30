"""HTTP API and dashboard."""
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from statistics import fmean

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

from . import config, postmortem
from .store import Store
from .worker import Worker

WEB = Path(__file__).parent.parent / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.store = Store(config.DB_PATH)
    app.state.worker = Worker(app.state.store)
    task = asyncio.create_task(app.state.worker.run())
    yield
    task.cancel()


app = FastAPI(title="Incident analysis platform", lifespan=lifespan)


@app.get("/api/health")
def health():
    worker = app.state.worker
    fresh = worker.last_tick is not None and time.time() - worker.last_tick < 30
    return {"collecting": fresh, "last_tick": worker.last_tick, "error": worker.last_error}


@app.get("/api/incidents")
def incidents(start: float = 0, end: float = 1e12):
    return app.state.store.incidents(start, end)


@app.get("/api/incidents/{incident_id}")
def incident(incident_id: str):
    if not (found := app.state.store.incident(incident_id)):
        raise HTTPException(404, "No such incident")
    return found


@app.get("/api/incidents/{incident_id}/postmortem", response_class=PlainTextResponse)
def incident_postmortem(incident_id: str):
    return postmortem.render(incident(incident_id))


@app.post("/api/evaluations", status_code=201)
async def add_evaluation(request: Request):
    app.state.store.save_evaluation(time.time(), await request.json())
    return {}


@app.get("/api/snapshot")
def snapshot(start: float | None = None, end: float | None = None):
    """Everything the dashboard draws for a period. A recording is this response in a file."""
    end = end or time.time()
    start = start or end - 1800
    nodes = {name: {"state": [], "rps": [], "error_rate": [], "p95": []} for name in config.TOPOLOGY}
    times = []
    for row in app.state.store.samples(start, end):
        if not times or times[-1] != row["ts"]:
            times.append(row["ts"])
        if row["node"] in nodes:
            for key, values in nodes[row["node"]].items():
                value = row[key]
                values.append(round(value, 4) if isinstance(value, float) else value)
    found = app.state.store.incidents(start, end)
    for inc in found:
        inc["postmortem"] = postmortem.render(inc)
    evaluation = app.state.store.latest_evaluation()
    if evaluation and not (evaluation["start"] < end and evaluation["end"] > start):
        evaluation = None
    return {
        "start": start, "end": end, "model": config.OLLAMA_MODEL,
        "limits": {"error_rate": config.ERROR_RATE_LIMIT, "p95": config.LATENCY_LIMIT},
        "topology": {n: {"kind": t.kind, "depends_on": t.depends_on} for n, t in config.TOPOLOGY.items()},
        "times": times, "nodes": nodes, "incidents": found, "evaluation": evaluation,
    }


@app.get("/metrics")
def metrics():
    """Incident numbers for Grafana, read from the database so they survive a restart."""
    registry = CollectorRegistry()
    total = Gauge("incidents_recorded", "Incidents by severity and category",
                  ["severity", "category"], registry=registry)
    open_now = Gauge("incidents_open", "Incidents open now", registry=registry)
    found = app.state.store.incidents()
    for inc in found:
        total.labels(f"SEV{inc['severity']}", inc["category"]).inc()
    open_now.set(sum(i["status"] == "open" for i in found))
    if found:
        Gauge("incident_mean_time_to_detect_seconds", "First error to detection", registry=registry).set(
            fmean(i["detected_at"] - i["started_at"] for i in found))
    if done := [i["recovered_at"] - i["started_at"] for i in found if i["recovered_at"]]:
        Gauge("incident_mean_time_to_recover_seconds", "First error to recovery", registry=registry).set(
            fmean(done))
    return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)


app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
