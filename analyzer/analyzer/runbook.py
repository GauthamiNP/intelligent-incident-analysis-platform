"""Recovery recommendations. They come from a reviewed file, never from the language model."""
import yaml

from .config import HERE, TOPOLOGY

RUNBOOK = yaml.safe_load((HERE / "runbook.yaml").read_text())


def recommend(category: str, node: str) -> list[dict]:
    entry = RUNBOOK.get(category, RUNBOOK["unknown"])
    steps = entry.get(TOPOLOGY[node].kind, entry["service"])
    return [{k: v.replace("{node}", node) for k, v in step.items()} for step in steps]


def follow_ups(category: str, node: str) -> list[str]:
    return [t.replace("{node}", node) for t in RUNBOOK.get(category, RUNBOOK["unknown"])["follow_up"]]
