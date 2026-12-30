"""Detection rules. Each looks at one observation; Detector adds the memory."""
from collections import Counter

from . import config
from .models import Observation, Signal


def evaluate(obs: Observation) -> list[Signal]:
    signals = []
    for name, s in obs.nodes.items():
        if not s.up:
            signals.append(Signal("node_down", name, f"{name} does not answer health checks"))
            continue
        if s.rps is None or s.rps < config.MIN_RPS:
            continue
        if s.error_rate is not None and s.error_rate > config.ERROR_RATE_LIMIT:
            signals.append(Signal("high_error_rate", name,
                                  f"{s.error_rate:.0%} of {name} requests fail"))
        if s.p95 is not None and s.p95 > config.LATENCY_LIMIT:
            signals.append(Signal("high_latency", name, f"{name} p95 latency is {s.p95:.1f}s"))
    errors = Counter(line.service for line in obs.logs if line.level == "error")
    for name, count in errors.items():
        if count >= config.LOG_SPIKE_LIMIT:
            signals.append(Signal("error_log_spike", name,
                                  f"{name} logged {count} errors in {config.WINDOW_SECONDS}s"))
    return signals


class Detector:
    """Only reports a signal once it has held for TICKS_TO_FIRE ticks in a row."""

    def __init__(self):
        self.streaks: dict[tuple[str, str], int] = {}

    def update(self, obs: Observation) -> list[Signal]:
        current = {(s.rule, s.node): s for s in evaluate(obs)}
        self.streaks = {key: self.streaks.get(key, 0) + 1 for key in current}
        return [s for key, s in current.items() if self.streaks[key] >= config.TICKS_TO_FIRE]
