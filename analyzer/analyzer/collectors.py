"""Reads metrics from Prometheus and error logs from Loki."""
import json
import math
from datetime import datetime

import httpx

from .categorize import categorize
from .config import LOKI_URL, PROMETHEUS_URL, TOPOLOGY, WINDOW_SECONDS
from .models import LogLine, NodeSample, Observation

W = f"[{WINDOW_SECONDS}s]"
QUERIES = {
    "up": ('up{job="services"}', "service"),
    "dependency": ("min by (dependency) (dependency_up)", "dependency"),
    "rps": (f"sum by (service) (rate(http_requests_total{W}))", "service"),
    "errors": (f'sum by (service) (rate(http_requests_total{{status=~"5.."}}{W}))', "service"),
    "p95": (f"histogram_quantile(0.95, sum by (service, le)"
            f" (rate(http_request_duration_seconds_bucket{W})))", "service"),
}


async def query_metric(client: httpx.AsyncClient, name: str) -> dict[str, float]:
    query, label = QUERIES[name]
    response = await client.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": query})
    response.raise_for_status()
    values = {r["metric"].get(label): float(r["value"][1]) for r in response.json()["data"]["result"]}
    return {k: v for k, v in values.items() if k in TOPOLOGY and math.isfinite(v)}


def build_samples(metrics: dict[str, dict[str, float]]) -> dict[str, NodeSample]:
    samples = {}
    for name, node in TOPOLOGY.items():
        if node.kind == "datastore":
            # Nobody left to probe it (its client is down) is not evidence that it is down.
            samples[name] = NodeSample(up=metrics["dependency"].get(name, 1) == 1)
            continue
        up = metrics["up"].get(name, 1) == 1
        rps = metrics["rps"].get(name)
        sample = NodeSample(up=up, rps=rps)
        if up and rps:
            sample.error_rate = min(1.0, metrics["errors"].get(name, 0.0) / rps)
            sample.p95 = metrics["p95"].get(name)
        samples[name] = sample
    return samples


def parse_line(service: str, ts_ns: str, line: str) -> LogLine | None:
    """Turn a raw log line into a LogLine. Lines that aren't our JSON keep their text."""
    try:
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError
    except ValueError:
        record = {"level": "error", "message": line}
    message = str(record.get("message", line))[:500]
    try:
        ts = datetime.fromisoformat(record["ts"]).timestamp()
    except (KeyError, TypeError, ValueError):
        ts = int(ts_ns) / 1e9
    peer = record.get("peer")
    return LogLine(
        ts=ts, service=service, level=str(record.get("level", "info")), message=message,
        peer=peer if peer in TOPOLOGY else None, category=categorize(message),
        trace_id=record.get("trace_id"))


async def query_logs(client: httpx.AsyncClient, now: float) -> list[LogLine]:
    services = "|".join(n for n, node in TOPOLOGY.items() if node.kind == "service")
    response = await client.get(f"{LOKI_URL}/loki/api/v1/query_range", params={
        "query": f'{{service=~"{services}", level=~"error|warning"}} != " -> "',
        "start": int((now - WINDOW_SECONDS) * 1e9), "end": int(now * 1e9), "limit": 2000})
    response.raise_for_status()
    lines = [parse_line(stream["stream"]["service"], ts, line)
             for stream in response.json()["data"]["result"] for ts, line in stream["values"]]
    return sorted((line for line in lines if line), key=lambda x: x.ts)


async def observe(client: httpx.AsyncClient, now: float) -> Observation:
    metrics = {name: await query_metric(client, name) for name in QUERIES}
    return Observation(now, build_samples(metrics), await query_logs(client, now))
