"""Injects failures into the running lab and writes down exactly what was done and when.

    python lab/inject.py                     every scenario once, in random order
    python lab/inject.py --rounds 2 --seed 7
    python lab/inject.py --only cache_outage

The analyzer never sees this ledger. lab/evaluate.py compares the two afterwards.
"""
import argparse
import json
import random
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).parent.parent
PORTS = {"gateway": 8101, "orders": 8102, "inventory": 8103, "payments": 8104, "loadgen": 8105}
ANALYZER = "http://127.0.0.1:8080"


def http(method: str, url: str, body: dict | None = None):
    request = urllib.request.Request(url, method=method, headers={"content-type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True)


def start(scenario: dict, rng: random.Random) -> dict:
    """Begin a failure. Ranges like [2.0, 3.0] become one random value."""
    if service := scenario.get("stop"):
        compose("stop", "-t", "1", service)
        return {"stop": service}
    fault = {k: round(rng.uniform(*v), 2) if isinstance(v, list) else v
             for k, v in scenario["fault"].items()}
    http("POST", f"http://127.0.0.1:{PORTS[scenario['service']]}/_fault", fault)
    return fault


def stop(scenario: dict) -> None:
    if service := scenario.get("stop"):
        compose("start", service)
    else:
        http("DELETE", f"http://127.0.0.1:{PORTS[scenario['service']]}/_fault")


def wait_until_quiet(limit: float = 120) -> None:
    """Wait for any open incident to close, so that the next failure starts from healthy."""
    deadline = time.time() + limit
    while time.time() < deadline:
        try:
            if not any(i["status"] == "open" for i in http("GET", f"{ANALYZER}/api/incidents")):
                return
        except urllib.error.URLError:
            pass
        time.sleep(3)
    print("  an incident is still open, continuing anyway")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", nargs="+", metavar="SCENARIO")
    parser.add_argument("--hold", type=float, nargs=2, default=[45, 70], metavar=("MIN", "MAX"),
                        help="seconds each failure lasts")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "ledger.json")
    args = parser.parse_args()

    scenarios = json.loads((Path(__file__).parent / "scenarios.json").read_text())
    if args.only:
        if unknown := set(args.only) - {s["id"] for s in scenarios}:
            parser.error(f"unknown scenario: {', '.join(sorted(unknown))}")
        scenarios = [s for s in scenarios if s["id"] in args.only]
    rng = random.Random(args.seed)
    ledger = {"seed": args.seed, "start": time.time(), "end": None, "faults": []}
    args.out.parent.mkdir(parents=True, exist_ok=True)

    wait_until_quiet()
    time.sleep(15)
    for _ in range(args.rounds):
        for scenario in rng.sample(scenarios, len(scenarios)):
            hold = rng.uniform(*args.hold)
            begun = time.time()
            settings = start(scenario, rng)
            print(f"{time.strftime('%H:%M:%S')} {scenario['id']} {settings} for {hold:.0f}s", flush=True)
            try:
                time.sleep(hold)
            finally:
                stop(scenario)
            ledger["faults"].append({
                "scenario": scenario["id"], "title": scenario["title"], "settings": settings,
                "expect": scenario["expect"], "start": begun, "end": time.time()})
            # Metrics look back 30s, so give them time to forget before checking for quiet.
            time.sleep(35)
            wait_until_quiet()
            ledger["end"] = time.time()
            args.out.write_text(json.dumps(ledger, indent=2))
    print(f"Ledger written to {args.out}")


if __name__ == "__main__":
    main()
