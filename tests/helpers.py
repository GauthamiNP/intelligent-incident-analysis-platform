"""Builds synthetic telemetry, so that the pipeline can be tested without the lab."""
from analyzer.categorize import categorize
from analyzer.config import TOPOLOGY
from analyzer.models import LogLine, NodeSample, Observation


def healthy() -> dict[str, NodeSample]:
    return {name: NodeSample() if node.kind == "datastore" else NodeSample(True, 8.0, 0.0, 0.05)
            for name, node in TOPOLOGY.items()}


def lines(ts, service, message, peer=None, count=20, level="error") -> list[LogLine]:
    return [LogLine(ts - 0.1 * i, service, level, message, peer, categorize(message)) for i in range(count)]


def observation(ts, logs=(), **changes) -> Observation:
    nodes = healthy()
    for name, values in changes.items():
        for key, value in values.items():
            setattr(nodes[name], key, value)
    return Observation(ts, nodes, list(logs))
