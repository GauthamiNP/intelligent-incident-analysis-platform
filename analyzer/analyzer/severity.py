"""Severity from customer impact: SEV1 is the worst."""
from .config import TOPOLOGY


def classify(peak_error_rate: dict[str, float], signals: dict[str, set[str]]) -> tuple[int, str]:
    """Return (level, reason) from the worst values seen during the incident."""
    entry = [n for n, node in TOPOLOGY.items() if node.user_facing]
    failing = max((peak_error_rate.get(n, 0.0) for n in entry), default=0.0)
    if any("node_down" in signals.get(n, ()) for n in entry):
        return 1, "the public entry point is down"
    if failing >= 0.5:
        return 1, f"up to {failing:.0%} of customer requests failed"
    if failing >= 0.1:
        return 2, f"up to {failing:.0%} of customer requests failed"
    if any(signals.get(n) for n in entry):
        return 3, "customers saw slow or occasionally failing requests"
    return 4, "no customer-facing impact measured"
