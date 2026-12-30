"""Incident summaries from a local Ollama model, checked against the measured facts.

The model only writes prose. Root cause, severity and recovery steps are decided before it
runs. A summary is rejected if it doesn't name the cause, contains a number that isn't in the
facts, speculates, or claims a fix. After three attempts a plain template is used instead.
"""
import json
import logging
import re

import httpx

from .config import LATENCY_LIMIT, OLLAMA_MODEL, OLLAMA_URL, TOPOLOGY

logger = logging.getLogger(__name__)
SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string"}, "impact": {"type": "string"}},
    "required": ["summary", "impact"],
}
SYSTEM = """You are an on-call engineer writing an incident report for colleagues.
Use only the facts given. Write plain past-tense sentences. Do not suggest fixes and do not guess.
"summary": two or three sentences. Say what failed, name the root cause, and say how it spread.
"impact": one sentence on what customers experienced: failed or slow requests, and nothing else.
Copy numbers exactly as they are written in the facts, or leave them out."""
ATTEMPTS = 3
# Small models like to pad reports with consequences nobody measured and fixes nobody made.
INVENTED = re.compile(r"\b(financial|revenue|could have|may have|might|potential(ly)?|likely|dissatisf\w+"
                      r"|frustrat\w+|reputation\w*|loss(es)?"
                      r"|(resolved|fixed|restored|solved|mitigated) (by|after|when|through)|ensur\w+)\b", re.I)


def facts(inc: dict) -> dict:
    """The only things the model gets to see."""
    down = [n for n, rules in inc["signals"].items() if "node_down" in rules]
    entry = next(n for n, node in TOPOLOGY.items() if node.user_facing)
    out = {
        "what happened": inc["title"], "root cause": inc["root_cause"],
        "failure type": inc["category"].replace("_", " "),
        "services that showed symptoms": inc["affected"],
        "most common errors": [f"{p['service']}: {p['message'][:160]}" for p in inc["log_patterns"][:3]],
    }
    if failed := inc["peak_error_rate"].get(entry, 0):
        out["customer requests that failed at the worst point"] = f"{failed:.0%}"
    else:
        out["customer impact"] = "requests were slow but none failed"
    if down:
        out["not running"] = down
    if inc["peak_p95"].get(entry, 0) > LATENCY_LIMIT:
        out["slowest customer response time (p95)"] = f"{inc['peak_p95'][entry]:.1f} seconds"
    return out


def problems(text: dict, given: dict, root: str) -> list[str]:
    """Reasons not to trust a generated summary. Empty means it passed."""
    source = json.dumps(given)
    # A percentage must match a percentage: "90 seconds" doesn't support "90%".
    number = r"\d+(?:\.\d+)?%?"
    known = set(re.findall(number, source))
    prose = f"{text['summary']} {text['impact']}"
    found = [f"number {n} is not in the facts" for n in re.findall(number, prose)
             if n not in known]
    found += [f'"{m.group()}" is not in the facts' for m in INVENTED.finditer(prose)]
    if root.lower() not in text["summary"].lower():
        found.append(f"summary does not name {root}")
    if not text["summary"].strip() or not text["impact"].strip():
        found.append("empty text")
    if len(text["summary"]) > 500 or len(text["impact"]) > 250:
        found.append("too long")
    return found


def template(inc: dict) -> dict:
    others = [n for n in inc["affected"] if n != inc["root_cause"]]
    spread = f" The failure spread to {', '.join(others)}." if others else ""
    return {"summary": f"{inc['title'][0].upper()}{inc['title'][1:]}.{spread}",
            "impact": f"{inc['severity_reason'][0].upper()}{inc['severity_reason'][1:]}.",
            "source": "template"}


async def summarize(client: httpx.AsyncClient, inc: dict) -> dict:
    given = facts(inc)
    prompt = json.dumps(given, indent=1)
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
    rejected = []
    try:
        for attempt in range(ATTEMPTS):
            response = await client.post(f"{OLLAMA_URL}/api/chat", timeout=120, json={
                "model": OLLAMA_MODEL, "messages": messages, "format": SCHEMA, "stream": False,
                "options": {"temperature": 0.3 * attempt, "seed": 7, "num_predict": 300}})
            response.raise_for_status()
            raw = response.json()["message"]["content"]
            try:
                text = json.loads(raw)
                found = problems(text, given, inc["root_cause"])
            except (ValueError, KeyError, TypeError, AttributeError):
                rejected.append(["not valid JSON"])
                continue
            if not found:
                return {"summary": text["summary"].strip(), "impact": text["impact"].strip(),
                        "source": OLLAMA_MODEL, "rejected": rejected}
            rejected.append(found)
            # Start over rather than show the model its own draft, which it tends to repeat.
            messages[1]["content"] = f"{prompt}\n\nAn earlier draft was rejected: {'; '.join(found)}."
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        logger.warning("Ollama summary failed, using the template: %s", exc or type(exc).__name__)
    return template(inc) | {"rejected": rejected}
