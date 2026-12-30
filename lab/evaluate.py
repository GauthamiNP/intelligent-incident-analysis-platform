"""Compares what the analyzer detected with the failures that were really injected.

    python lab/evaluate.py                                    print the scores
    python lab/evaluate.py --record recordings/latest.json    also save a dashboard recording
"""
import argparse
import json
from pathlib import Path
from statistics import median
from urllib.request import urlopen

from inject import ANALYZER, ROOT, http

GRACE = 40  # an incident may open this long after a fault ends and still belong to it


def compare(ledger: dict, incidents: list[dict]) -> dict:
    unmatched = sorted(incidents, key=lambda i: i["detected_at"])
    results = []
    for fault in ledger["faults"]:
        during = [i for i in unmatched if fault["start"] <= i["detected_at"] <= fault["end"] + GRACE]
        unmatched = [i for i in unmatched if i not in during]
        row = {k: fault[k] for k in ("scenario", "title", "settings", "expect", "start", "end")}
        row["incidents"] = [i["id"] for i in during]
        if expect := fault["expect"]:
            row["detected"] = bool(during)
            if during:
                first = during[0]
                row |= {
                    "root_cause": first["root_cause"], "category": first["category"],
                    "severity": first["severity"],
                    "root_cause_ok": first["root_cause"] == expect["root_cause"],
                    "category_ok": first["category"] == expect["category"],
                    "seconds_to_detect": round(first["detected_at"] - fault["start"], 1),
                    "seconds_to_recover": round(first["recovered_at"] - fault["start"], 1)
                    if first["recovered_at"] else None,
                }
        results.append(row)

    real = [r for r in results if r["expect"]]
    found = [r for r in real if r["detected"]]
    # Extra incidents during one fault, incidents during harmless events, and incidents out of nowhere.
    false_alarms = (sum(len(r["incidents"]) - 1 for r in found)
                    + sum(len(r["incidents"]) for r in results if not r["expect"]) + len(unmatched))
    recoveries = [r["seconds_to_recover"] for r in found if r["seconds_to_recover"] is not None]
    return {
        "start": ledger["start"], "end": ledger["end"], "seed": ledger["seed"], "faults": results,
        "totals": {
            "injected": len(real), "detected": len(found), "harmless": len(results) - len(real),
            "false_alarms": false_alarms,
            "root_cause_correct": sum(r["root_cause_ok"] for r in found),
            "category_correct": sum(r["category_ok"] for r in found),
            "median_seconds_to_detect": median(r["seconds_to_detect"] for r in found) if found else None,
            "median_seconds_to_recover": median(recoveries) if recoveries else None,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--ledger", type=Path, default=ROOT / "data" / "ledger.json")
    parser.add_argument("--record", type=Path, metavar="FILE")
    args = parser.parse_args()

    ledger = json.loads(args.ledger.read_text())
    period = f"start={ledger['start']}&end={ledger['end']}"
    report = compare(ledger, http("GET", f"{ANALYZER}/api/incidents?{period}"))
    http("POST", f"{ANALYZER}/api/evaluations", report)

    print(f"{'scenario':<22}{'detected':<10}{'root cause':<13}{'category':<21}{'detect':>7}{'recover':>9}")
    for r in report["faults"]:
        if not r["expect"]:
            print(f"{r['scenario']:<22}{'FALSE ALARM' if r['incidents'] else 'quiet, as it should be'}")
        elif not r["detected"]:
            print(f"{r['scenario']:<22}MISSED")
        else:
            cause = r["root_cause"] + ("" if r["root_cause_ok"] else " (X)")
            category = r["category"] + ("" if r["category_ok"] else " (X)")
            recover = f"{r['seconds_to_recover']:.0f}s" if r["seconds_to_recover"] is not None else "-"
            print(f"{r['scenario']:<22}{'yes':<10}{cause:<13}{category:<21}"
                  f"{r['seconds_to_detect']:>6.0f}s{recover:>9}")
    print(json.dumps(report["totals"], indent=2))

    if args.record:
        with urlopen(f"{ANALYZER}/api/snapshot?{period}", timeout=30) as response:
            recording = json.load(response)
        args.record.parent.mkdir(parents=True, exist_ok=True)
        args.record.write_text(json.dumps(recording, separators=(",", ":")))
        print(f"Recording saved to {args.record} ({args.record.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
