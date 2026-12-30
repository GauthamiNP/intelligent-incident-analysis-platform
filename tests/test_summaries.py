import asyncio
import json

import httpx
import pytest
from helpers import lines, observation
from test_incidents import play

from analyzer import postmortem, summarize

GOOD = {"summary": "Redis went down and inventory could not reserve stock.",
        "impact": "Up to 90% of customer requests failed."}


def incident():
    return play(lambda ts: observation(
        ts, lines(ts, "inventory", "Redis command failed: Error -2 connecting to redis:6379", "redis"),
        redis={"up": False}, inventory={"error_rate": 0.9}, gateway={"error_rate": 0.9}))


def run(*replies):
    """Summarize with a fake Ollama that gives these replies in order."""
    queue = list(replies)

    def handler(request):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json={"message": {"content": json.dumps(reply)}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await summarize.summarize(client, incident())
    return asyncio.run(go())


def test_accurate_summary_is_used():
    result = run(GOOD)
    assert result["summary"] == GOOD["summary"] and result["rejected"] == []


def test_invented_numbers_and_wrong_causes_are_rejected_then_retried():
    result = run(GOOD | {"impact": "It cost 5000 customers their orders."}, GOOD)
    assert result["impact"] == GOOD["impact"] and len(result["rejected"]) == 1
    result = run(*[GOOD | {"summary": "Payments failed."}] * summarize.ATTEMPTS)
    assert result["source"] == "template" and "redis" in result["summary"].lower()


@pytest.mark.parametrize("impact", [
    "This could have caused financial losses.",
    "The incident was resolved by updating the API keys.",
    "Requests failed. " * 20,
])
def test_padding_is_rejected(impact):
    assert run(GOOD | {"impact": impact}, GOOD)["rejected"]


def test_broken_json_is_retried():
    result = run("not an object", GOOD)
    assert result["summary"] == GOOD["summary"] and result["rejected"] == [["not valid JSON"]]


def test_template_is_used_when_ollama_is_away():
    assert run(httpx.ConnectError("refused"))["source"] == "template"


def test_postmortem_has_every_section():
    inc = incident()
    inc["ai"] = summarize.template(inc)
    text = postmortem.render(inc)
    for heading in ("Summary", "Impact", "Timeline", "Root cause analysis", "Error patterns",
                    "Recovery steps", "Follow-up actions"):
        assert f"## {heading}" in text
    assert "docker compose up -d redis" in text and "{node}" not in text
