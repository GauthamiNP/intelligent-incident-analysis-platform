"""Ranks which node most likely caused an incident.

Every node collects points from evidence gathered over the whole incident:
its own health, the errors that point at it, and whether anything it depends on
is also unhealthy. The reasons are kept next to the score so a person can check them.
"""
from collections import Counter

from .categorize import BLAMES_PEER
from .config import TOPOLOGY
from .models import Candidate, LogLine

LOCAL_CATEGORIES = ("resource_exhaustion", "authentication", "application_error")


def blamed_node(line: LogLine) -> str:
    """The node a log line points at: the callee for call failures, else the author."""
    if line.peer and line.category in BLAMES_PEER:
        return line.peer
    return line.service


def rank(signals: dict[str, set[str]], blame: Counter) -> list[Candidate]:
    """signals: node -> rules that fired. blame: (node, category) -> number of log lines."""
    blame_by_node = Counter()
    for (node, category), count in blame.items():
        # "Upstream X responded 502" says X is broken, not that X is where it started.
        blame_by_node[node] += count * (0.25 if category == "upstream_error" else 1)
    total = sum(blame_by_node.values())

    candidates = []
    for name in signals.keys() | blame_by_node.keys():
        rules, score, evidence = signals.get(name, set()), 0.0, []
        sick_dependencies = [d for d in TOPOLOGY[name].depends_on if signals.get(d)]
        if "node_down" in rules:
            score += 5
            evidence.append(f"{name} stopped answering health checks")
        if total and blame_by_node[name]:
            share = blame_by_node[name] / total
            score += 3 * share
            evidence.append(f"{share:.0%} of the weighted error-log evidence points at {name}")
        for rule, text in (("high_latency", "is slow"), ("high_error_rate", "is failing requests")):
            if rule in rules and not sick_dependencies:
                score += 2
                evidence.append(f"{name} {text} while everything it depends on looks healthy")
        if score:
            candidates.append(Candidate(name, round(score, 2), evidence))
    return sorted(candidates, key=lambda c: (-c.score, c.node))


def incident_category(root: str, rules: set[str], blame: Counter) -> str:
    """What kind of failure the root node had."""
    if "node_down" in rules:
        return "outage"
    local = {c: blame[(root, c)] for c in LOCAL_CATEGORIES if blame[(root, c)]}
    if local:
        return max(local, key=local.get)
    if "high_latency" in rules or blame[(root, "timeout")]:
        return "latency"
    if blame[(root, "connection")]:
        return "outage"
    return "unknown"


def confidence(candidates: list[Candidate]) -> float:
    total = sum(c.score for c in candidates)
    return round(candidates[0].score / total, 2) if total else 0.0
