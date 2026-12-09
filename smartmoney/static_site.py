"""Build a self-contained static snapshot of the website (no server needed).

    python -m smartmoney.static_site          # -> web/dist-static/

Research pages read the committed result files. The Radar reads saved snapshots of a fixed
set of popular tickers; searching any other ticker needs the live API server.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess

from . import config

log = logging.getLogger(__name__)
TICKERS = ["AAPL", "NVDA", "TSLA", "GME", "AMZN", "JPM", "META", "OXY"]
WEB = config.ROOT / "web"
OUT = WEB / "dist-static"


def build() -> None:
    from .api import company as co
    env = {**os.environ, "VITE_STATIC": "1"}
    subprocess.run(["npx", "vite", "build", "--outDir", "dist-static", "--emptyOutDir"], cwd=WEB, env=env, check=True)
    data = OUT / "data"
    for mod in ("insiders", "institutions", "crowd", "congress", "synthesis", "sentiment", "fair"):
        src = config.RESULTS / mod
        if src.exists():
            shutil.copytree(src, data / mod, dirs_exist_ok=True)
    shutil.copy(config.RESULTS / "validation.json", data / "validation.json")
    (data / "company").mkdir(parents=True, exist_ok=True)
    index = []
    for t in TICKERS:
        try:
            d = co.company(t)
        except Exception as e:  # a failed snapshot is skipped, never faked
            log.warning("snapshot %s failed: %s", t, e)
            continue
        if d is None:
            continue
        txt = json.dumps(d, default=str).replace("NaN", "null").replace("Infinity", "null")
        (data / "company" / f"{t}.json").write_text(txt)
        index.append({"ticker": t, "name": d["overview"]["name"], "cik": d["overview"]["cik"],
                      "exchange": d["overview"].get("exchange"), "snapshot": d["price"].get("last_date")})
        log.info("snapshot %s: %.0f KB", t, len(txt) / 1024)
    (data / "company" / "index.json").write_text(json.dumps(index))
    # The publishing host wraps the page in its own document skeleton: keep only head + body content.
    html = (OUT / "index.html").read_text()
    head = re.search(r"<head>(.*?)</head>", html, re.S).group(1)
    body = re.search(r"<body>(.*?)</body>", html, re.S).group(1)
    head = re.sub(r'<meta charset="UTF-8" />\s*|<meta name="viewport"[^>]*>\s*', "", head)
    search = ('<meta name="claude:search" content="Quantitative research terminal testing whether following corporate '
              'insiders, hedge funds and crowd attention earns alpha. Readers browse dark, Bloomberg-style research pages '
              'with event studies, placebo tests, factor-adjusted portfolios and a per-ticker Smart Money Radar.">')
    head = head.replace("</title>", "</title>\n    " + search, 1)
    (OUT / "index.html").write_text(head.strip() + "\n" + body.strip() + "\n")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    log.info("static site: %s (%.1f MB)", OUT, size / 1e6)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    build()
