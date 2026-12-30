"""Settings from the environment, and the service map."""
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

HERE = Path(__file__).parent

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://localhost:9090")
LOKI_URL = os.environ.get("LOKI_URL", "http://localhost:3100")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:1.5b")
DB_PATH = os.environ.get("DB_PATH", "incidents.db")

TICK_SECONDS = 5
WINDOW_SECONDS = 30

# Detection thresholds
ERROR_RATE_LIMIT = 0.05      # share of requests that end in a 5xx
LATENCY_LIMIT = 1.0          # p95, seconds
MIN_RPS = 0.5                # below this, ratios mean nothing
LOG_SPIKE_LIMIT = 10         # error lines per window
TICKS_TO_FIRE = 2            # consecutive bad ticks before a signal fires
TICKS_TO_CLEAR = 4           # consecutive clean ticks before an incident closes


@dataclass(frozen=True)
class Node:
    name: str
    kind: str
    depends_on: tuple[str, ...]
    user_facing: bool = False


def load_topology(path: Path = HERE / "topology.yaml") -> dict[str, Node]:
    raw = yaml.safe_load(path.read_text())
    return {name: Node(name, n["kind"], tuple(n["depends_on"]), n.get("user_facing", False))
            for name, n in raw.items()}


TOPOLOGY = load_topology()
