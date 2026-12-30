"""Data passed between the stages of the pipeline."""
from dataclasses import dataclass, field


@dataclass
class LogLine:
    ts: float
    service: str
    level: str
    message: str
    peer: str | None = None
    category: str = "unknown"
    trace_id: str | None = None


@dataclass
class NodeSample:
    """One node at one tick. Rates are None when there was no traffic or no answer."""
    up: bool = True
    rps: float | None = None
    error_rate: float | None = None
    p95: float | None = None


@dataclass
class Observation:
    ts: float
    nodes: dict[str, NodeSample]
    logs: list[LogLine] = field(default_factory=list)


@dataclass(frozen=True)
class Signal:
    """A detection rule that is firing for a node."""
    rule: str      # node_down | high_error_rate | high_latency | error_log_spike
    node: str
    detail: str


@dataclass
class Candidate:
    node: str
    score: float
    evidence: list[str]
