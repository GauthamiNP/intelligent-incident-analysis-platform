"""Renders a resolved incident as a Markdown postmortem."""
from datetime import UTC, datetime


def clock(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%H:%M:%S")


def seconds(value: float) -> str:
    minutes, rest = divmod(round(value), 60)
    return f"{minutes}m {rest}s" if minutes else f"{rest}s"


def cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def render(inc: dict) -> str:
    end = inc["recovered_at"]
    text = inc["ai"]
    date = datetime.fromtimestamp(inc["started_at"], UTC).strftime("%Y-%m-%d")
    writer = "a template" if text["source"] == "template" else f"{text['source']} running locally in Ollama"
    lines = [
        f"# Postmortem {inc['id']}: {inc['title']}", "",
        "| | |", "|---|---|",
        f"| Date | {date} (times in UTC) |",
        f"| Severity | SEV{inc['severity']}: {inc['severity_reason']} |",
        f"| Failure type | {inc['category'].replace('_', ' ')} |",
        f"| Root cause | {inc['root_cause']} ({inc['confidence']:.0%} of the evidence score) |",
        f"| Services with symptoms | {', '.join(inc['affected'])} |",
        f"| First error to detection | {seconds(inc['detected_at'] - inc['started_at'])} |",
        f"| First error to recovery | {seconds(end - inc['started_at']) if end else 'still open'} |",
        "", "## Summary", "", text["summary"], "", "## Impact", "", text["impact"], "",
        "## Timeline", "", *[f"- **{clock(e['ts'])}** {e['text']}" for e in inc["timeline"]],
        "", "## Root cause analysis", "",
    ]
    for c in inc["candidates"]:
        lines += [f"**{c['node']}** scored {c['score']}", "", *[f"- {e}" for e in c["evidence"]], ""]
    if inc["log_patterns"]:
        lines += ["## Error patterns", "", "| Count | Service | Category | Example |", "|---:|---|---|---|"]
        lines += [f"| {p['count']} | {p['service']} | {p['category'].replace('_', ' ')} | {cell(p['message'])} |"
                  for p in inc["log_patterns"]]
        lines.append("")
    lines += ["## Recovery steps", ""]
    lines += [f"{i}. {s['do']}" + (f"\n   `{s['run']}`" if "run" in s else "")
              for i, s in enumerate(inc["recommendations"], 1)]
    lines += ["", "## Follow-up actions", "", *[f"- [ ] {f}" for f in inc["follow_ups"]], "",
              f"_The summary and impact were written by {writer}. Everything else is measured or rule-based._", ""]
    return "\n".join(lines)
