"""Groups signals into incidents and follows each one until the system is healthy again."""
import uuid
from collections import Counter
from dataclasses import dataclass, field

from . import config, rootcause, runbook, severity
from .categorize import fingerprint
from .models import Observation, Signal

TITLES = {
    "outage": "{} is down", "latency": "{} is responding slowly",
    "application_error": "{} is throwing exceptions",
    "resource_exhaustion": "{} ran out of database connections",
    "authentication": "{} credentials are being rejected", "unknown": "{} is failing",
}


@dataclass
class Tracker:
    """The open incident, with everything seen since it began."""
    id: str
    started_at: float
    detected_at: float
    signals: dict[str, set[str]] = field(default_factory=dict)
    blame: Counter = field(default_factory=Counter)
    patterns: dict[tuple, dict] = field(default_factory=dict)
    peak_error_rate: dict[str, float] = field(default_factory=dict)
    peak_p95: dict[str, float] = field(default_factory=dict)
    timeline: list[dict] = field(default_factory=list)
    seen_until: float = 0.0
    clean_ticks: int = 0
    recovered_at: float | None = None
    resolved_at: float | None = None
    level: int = 5
    severity_reason: str = ""
    candidates: list = field(default_factory=list)
    category: str = "unknown"

    def note(self, ts: float, kind: str, text: str) -> None:
        self.timeline.append({"ts": ts, "kind": kind, "text": text})

    @property
    def root(self) -> str:
        return self.candidates[0].node if self.candidates else next(iter(self.signals))


def _add_logs(t: Tracker, obs: Observation) -> None:
    for line in obs.logs:
        if line.ts <= t.seen_until or line.level != "error":
            continue
        t.blame[(rootcause.blamed_node(line), line.category)] += 1
        key = (line.service, fingerprint(line.message))
        entry = t.patterns.setdefault(key, {
            "service": line.service, "peer": line.peer, "category": line.category,
            "message": line.message, "trace_id": line.trace_id, "first_seen": line.ts, "count": 0})
        entry["count"] += 1
    t.seen_until = max([t.seen_until, *(line.ts for line in obs.logs)])


def _add_metrics(t: Tracker, obs: Observation) -> None:
    for name, s in obs.nodes.items():
        if s.error_rate:
            t.peak_error_rate[name] = max(t.peak_error_rate.get(name, 0), s.error_rate)
        if s.p95:
            t.peak_p95[name] = max(t.peak_p95.get(name, 0), s.p95)


def _reassess(t: Tracker, ts: float) -> None:
    previous = t.candidates[0].node if t.candidates else None
    t.candidates = rootcause.rank(t.signals, t.blame)
    t.category = rootcause.incident_category(t.root, t.signals.get(t.root, set()), t.blame)
    if t.root != previous:
        verb = "Root cause revised to" if previous else "Most likely root cause:"
        t.note(ts, "analysis", f"{verb} {t.root}")
    level, t.severity_reason = severity.classify(t.peak_error_rate, t.signals)
    if level < t.level:
        t.note(ts, "severity", f"{'Raised to' if t.level < 5 else 'Classified as'} SEV{level}: {t.severity_reason}")
        t.level = level


class IncidentManager:
    """One incident is open at a time: every node in this lab is connected, so signals that
    overlap in time are treated as one failure spreading."""

    def __init__(self):
        self.open: Tracker | None = None
        self.last_closed_at = 0.0

    def update(self, obs: Observation, signals: list[Signal]) -> Tracker | None:
        """Feed one tick. Returns the incident it changed, closed ones included."""
        t = self.open
        if t is None:
            if not signals:
                return None
            t = self.open = self._begin(obs)
        if signals:
            for s in signals:
                if s.rule not in t.signals.setdefault(s.node, set()):
                    t.signals[s.node].add(s.rule)
                    t.note(obs.ts, "signal", s.detail)
            t.clean_ticks, t.recovered_at = 0, None
            _add_metrics(t, obs)
            _add_logs(t, obs)
            _reassess(t, obs.ts)
            return t
        t.clean_ticks += 1
        if t.clean_ticks == 1:
            t.recovered_at = obs.ts
        if t.clean_ticks >= config.TICKS_TO_CLEAR:
            t.note(t.recovered_at, "recovery", "All signals cleared")
            t.resolved_at = obs.ts
            t.note(obs.ts, "resolved", f"No new signals for {config.TICKS_TO_CLEAR} checks, incident closed")
            self.open, self.last_closed_at = None, obs.ts
        return t

    def _begin(self, obs: Observation) -> Tracker:
        # The first error since the last incident is the best guess at when this one started.
        errors = [x for x in obs.logs if x.level == "error" and x.ts > self.last_closed_at]
        started = min((x.ts for x in errors), default=obs.ts)
        t = Tracker(id=f"INC-{uuid.uuid4().hex[:6].upper()}", started_at=started, detected_at=obs.ts,
                    seen_until=self.last_closed_at)
        if errors:
            t.note(started, "log", f"First error, from {errors[0].service}: {errors[0].message[:140]}")
        t.note(obs.ts, "detected", "Incident opened")
        return t


def to_dict(t: Tracker) -> dict:
    root, patterns = t.root, sorted(t.patterns.values(), key=lambda p: -p["count"])
    return {
        "id": t.id, "status": "resolved" if t.resolved_at else "open",
        "title": TITLES[t.category].format(root), "severity": t.level,
        "severity_reason": t.severity_reason, "category": t.category, "root_cause": root,
        "confidence": rootcause.confidence(t.candidates),
        "candidates": [vars(c) for c in t.candidates[:4]],
        "affected": sorted(t.signals), "started_at": t.started_at, "detected_at": t.detected_at,
        "recovered_at": t.recovered_at if t.resolved_at else None, "resolved_at": t.resolved_at,
        "signals": {n: sorted(r) for n, r in sorted(t.signals.items())},
        "peak_error_rate": {k: round(v, 3) for k, v in t.peak_error_rate.items()},
        "peak_p95": {k: round(v, 2) for k, v in t.peak_p95.items()},
        "error_categories": dict(Counter({c: sum(p["count"] for p in patterns if p["category"] == c)
                                          for c in {p["category"] for p in patterns}}).most_common()),
        "log_patterns": patterns[:8], "timeline": sorted(t.timeline, key=lambda e: e["ts"]),
        "recommendations": runbook.recommend(t.category, root),
        "follow_ups": runbook.follow_ups(t.category, root),
    }
