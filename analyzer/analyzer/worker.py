"""The loop: observe, detect, correlate, store, and ask for summaries in the background."""
import asyncio
import logging
import time

import httpx

from . import config, summarize
from .collectors import observe
from .incidents import IncidentManager, to_dict
from .models import Observation, Signal
from .rules import Detector
from .store import Store

logger = logging.getLogger(__name__)


def node_state(name: str, obs: Observation, signals: list[Signal]) -> str:
    if not obs.nodes[name].up:
        return "down"
    return "degraded" if any(s.node == name for s in signals) else "healthy"


class Worker:
    def __init__(self, store: Store):
        self.store = store
        self.detector = Detector()
        self.manager = IncidentManager()
        self.summaries: dict[str, dict] = {}
        self.summary_lock = asyncio.Lock()
        self.tasks: set[asyncio.Task] = set()
        self.last_tick: float | None = None
        self.last_error: str | None = None

    async def run(self) -> None:
        async with httpx.AsyncClient(timeout=4) as client:
            while True:
                started = time.monotonic()
                try:
                    self.process(await observe(client, time.time()), client)
                    self.last_tick, self.last_error = time.time(), None
                except (httpx.HTTPError, KeyError, ValueError) as exc:
                    self.last_error = f"{type(exc).__name__}: {exc}"
                    logger.warning("Could not read telemetry: %s", self.last_error)
                await asyncio.sleep(max(0, config.TICK_SECONDS - (time.monotonic() - started)))

    def process(self, obs: Observation, client: httpx.AsyncClient) -> None:
        signals = self.detector.update(obs)
        self.store.save_samples(obs.ts, [
            (name, node_state(name, obs, signals), s.rps, s.error_rate, s.p95)
            for name, s in obs.nodes.items()])
        tracker = self.manager.update(obs, signals)
        if tracker is None:
            return
        incident = to_dict(tracker)
        incident["ai"] = self.summaries.get(tracker.id) or summarize.template(incident)
        self.store.save_incident(incident)
        # Once when there is enough evidence to describe, and again with the final facts.
        ticks_open = round((obs.ts - tracker.detected_at) / config.TICK_SECONDS)
        if ticks_open == 3 or tracker.resolved_at:
            task = asyncio.create_task(self.write_summary(client, incident))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)

    async def write_summary(self, client: httpx.AsyncClient, incident: dict) -> None:
        async with self.summary_lock:  # one at a time: the model shares the CPU with the lab
            text = await summarize.summarize(client, incident)
        self.summaries[incident["id"]] = text
        current = self.store.incident(incident["id"])
        current["ai"] = text
        self.store.save_incident(current)
