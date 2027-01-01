"""Build a static demo site from the made-up data: the three reports and a front page.

    python scripts/build_demo.py [folder]

It only ever runs the sample path, so nothing from inbox/, output/ or .env can end up in it.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scout.core import report  # noqa: E402

PAGES = {
    "homes_brief.html": ("Real estate", "What is the most I should pay for this building?"),
    "cars_alert.html": ("Car leases", "Did a lease worth calling about just get posted?"),
    "rates.html": ("Mortgage rates", "What did this week's rate do to the payment?"),
}


def build(site):
    with tempfile.TemporaryDirectory() as work:
        env = {**os.environ, "DBT_TARGET_PATH": f"{work}/target", "DBT_LOG_PATH": f"{work}/logs"}
        subprocess.run([sys.executable, "-m", "scout", "--output", work, "demo"], cwd=ROOT, env=env, check=True)
        shutil.rmtree(site, ignore_errors=True)
        site.mkdir(parents=True)
        for name in PAGES:
            page = (Path(work) / name).read_text(encoding="utf-8")
            page = page.replace('<a href="/" id="overview" hidden>', '<a href="index.html" id="overview">')
            # invented posts have nowhere to go, so their titles are not links
            page = re.sub(r'<a href="https://example\.com[^"]*"[^>]*>(.*?)</a>', r"\1", page, flags=re.S)
            page = page.replace(" Run without --sample for the real series.", "")
            (site / name).write_text(page, encoding="utf-8")
    report.render("demo.html", site / "index.html", pages=PAGES)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "site").resolve())
