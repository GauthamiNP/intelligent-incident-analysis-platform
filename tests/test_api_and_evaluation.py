import json
from pathlib import Path

import pytest
from analyzer.runbook import RUNBOOK
from analyzer.store import Store
from evaluate import compare
from fastapi.testclient import TestClient
from test_summaries import incident

from analyzer import api, config, summarize

LAB = Path(__file__).parent.parent / "lab"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))

    async def idle(self):
        pass
    monkeypatch.setattr(api.Worker, "run", idle)
    with TestClient(api.app) as c:
        inc = incident()
        inc["ai"] = summarize.template(inc)
        api.app.state.store.save_incident(inc)
        api.app.state.store.save_samples(inc["detected_at"], [
            (n, "healthy", 8.0, 0.0, 0.05) for n in config.TOPOLOGY])
        c.incident = inc
        yield c


def test_incident_endpoints(client):
    assert client.get("/api/incidents").json()[0]["id"] == client.incident["id"]
    assert client.get("/api/incidents/INC-NOPE").status_code == 404
    page = client.get(f"/api/incidents/{client.incident['id']}/postmortem")
    assert page.text.startswith("# Postmortem INC-")


def test_snapshot_has_what_the_dashboard_needs(client):
    at = client.incident["detected_at"]
    body = client.get("/api/snapshot", params={"start": at - 60, "end": at + 60}).json()
    assert len(body["times"]) == 1 and body["nodes"]["orders"]["rps"] == [8.0]
    assert "## Timeline" in body["incidents"][0]["postmortem"]


def test_metrics_for_grafana(client):
    text = client.get("/metrics").text
    assert 'incidents_recorded{category="outage",severity="SEV1"} 1.0' in text
    assert "incident_mean_time_to_recover_seconds" in text


def test_store_survives_reopening(tmp_path):
    path = str(tmp_path / "x.db")
    Store(path).save_incident({"id": "INC-1", "detected_at": 5.0})
    assert Store(path).incident("INC-1")["detected_at"] == 5.0


def fault(start, expect):
    return {"scenario": "x", "title": "x", "settings": {}, "expect": expect, "start": start, "end": start + 50}


def found(at, cause="redis", category="outage"):
    return {"id": f"INC-{at}", "detected_at": at, "recovered_at": at + 60, "severity": 1,
            "root_cause": cause, "category": category}


def test_evaluation_counts_hits_misses_wrong_causes_and_false_alarms():
    outage = {"root_cause": "redis", "category": "outage"}
    ledger = {"start": 0, "end": 1000, "seed": 1, "faults": [
        fault(100, outage), fault(300, outage), fault(500, outage), fault(700, None)]}
    totals = compare(ledger, [found(120), found(320, cause="orders"), found(720), found(950)])["totals"]
    assert totals == {
        "injected": 3, "detected": 2, "harmless": 1, "false_alarms": 2, "root_cause_correct": 1,
        "category_correct": 2, "median_seconds_to_detect": 20, "median_seconds_to_recover": 80}


def test_scenarios_name_real_nodes_and_known_categories():
    for scenario in json.loads((LAB / "scenarios.json").read_text()):
        if scenario["expect"]:
            assert scenario["expect"]["root_cause"] in config.TOPOLOGY
            assert scenario["expect"]["category"] in RUNBOOK
