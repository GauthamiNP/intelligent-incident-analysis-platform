"""Builds the recorded dashboard as a static site: the live page plus one saved run.

    python lab/build_site.py        writes site/, ready for any static host
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).parent.parent
SITE = ROOT / "site"

if __name__ == "__main__":
    shutil.copytree(ROOT / "analyzer" / "web", SITE, dirs_exist_ok=True)
    shutil.copy(ROOT / "recordings" / "latest.json", SITE / "recording.json")
    page = SITE / "index.html"
    page.write_text(page.read_text().replace('data-mode="live"', 'data-mode="recorded"'))
    print(f"Built {SITE}")
