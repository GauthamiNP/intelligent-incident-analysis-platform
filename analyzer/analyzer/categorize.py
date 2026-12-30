"""Sorts error messages into categories, and groups messages that differ only in details."""
import re

# First match wins, so specific patterns come before general ones.
PATTERNS = [
    ("resource_exhaustion", r"pool timeout|couldn't get a connection|pool exhausted|too many connections"
                            r"|out of memory|no space left|too many open files"),
    ("authentication", r"\b401\b|\b403\b|unauthori[sz]ed|forbidden|api key|expired (token|key|cert)"
                       r"|authentication failed|permission denied"),
    ("connection", r"could not connect|connection (refused|reset|failed|error|closed)|error connecting"
                   r"|failed to resolve|name or service not known|no address associated"
                   r"|temporary failure in name resolution|terminating connection|server closed"
                   r"|unreachable|error \d+ connecting|connecting to \S+:\d+"),
    ("timeout", r"timed? ?out|deadline exceeded"),
    ("upstream_error", r"^upstream \S+ responded 5\d\d"),
    ("application_error", r"unhandled \w+|traceback|exception|(key|type|value|attribute|index)error"),
]
COMPILED = [(name, re.compile(pattern, re.I)) for name, pattern in PATTERNS]

# Which end of a call is to blame when a line with this category names a peer.
BLAMES_PEER = {"connection", "timeout", "upstream_error"}


def categorize(message: str) -> str:
    return next((name for name, rx in COMPILED if rx.search(message)), "unknown")


def fingerprint(message: str) -> str:
    """Strip ids, numbers and quoted values so repeats of one error count as one pattern."""
    text = re.sub(r"\b[0-9a-f]{8,}\b", "<id>", message, flags=re.I)
    text = re.sub(r"\d+(\.\d+)*", "<n>", text)
    return re.sub(r"\s+", " ", text).strip()[:160]
