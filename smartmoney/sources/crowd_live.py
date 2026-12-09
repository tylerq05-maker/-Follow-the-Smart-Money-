"""Live crowd voice for the Radar: Stocktwits sentiment and news headlines.

Stocktwits: recent public messages for a symbol. Some posters tag a message Bullish or Bearish
themselves; the share of tags is reported as-is (self-selected posters, recent only, not a
historical series, and not used in any backtest).
Headlines: Google News RSS search for the company name — the latest articles only.
"""
from __future__ import annotations

import html
import logging
import time
from email.utils import parsedate_to_datetime
from urllib.parse import quote

from lxml import etree

from .. import http

log = logging.getLogger(__name__)
UA = {"User-Agent": "FollowTheSmartMoney/0.3 (academic research project)"}
_CACHE: dict[str, tuple[float, dict]] = {}


def _cached(key: str, ttl: float, fn):
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (time.time(), val)
    return val


def stocktwits(ticker: str, pages: int = 4) -> dict:
    def fetch():
        msgs, cursor = [], None
        for _ in range(pages):
            url = f"https://api.stocktwits.com/api/2/streams/symbol/{quote(ticker.upper())}.json"
            r = http.get(url, params={"max": cursor} if cursor else None, headers=UA, ok_404=True, retries=1)
            if r is None:
                return {"available": False, "reason": "Symbol not found on Stocktwits"}
            d = r.json()
            msgs += d.get("messages", [])
            cursor = (d.get("cursor") or {}).get("max")
            if not (d.get("cursor") or {}).get("more") or not cursor:
                break
            time.sleep(0.5)
        if not msgs:
            return {"available": False, "reason": "No recent messages"}
        tags = [((m.get("entities") or {}).get("sentiment") or {}).get("basic") for m in msgs]
        bull, bear = tags.count("Bullish"), tags.count("Bearish")
        from ..research.sentiment import score_messages  # validated model; None until trained
        probs = score_messages([html.unescape(m.get("body") or "") for m in msgs])
        times = sorted(m["created_at"] for m in msgs)
        return {"available": True, "n_messages": len(msgs), "n_tagged": bull + bear, "bullish": bull, "bearish": bear,
                "bullish_share": bull / (bull + bear) if bull + bear else None,
                "from": times[0], "to": times[-1],
                "model_bullish_share": float(probs.mean()) if probs is not None else None,
                "model_bullish_share_untagged": (float(probs[[t is None for t in tags]].mean())
                                                 if probs is not None and None in tags else None),
                "latest": [{"created_at": m["created_at"], "sentiment": t,
                            "body": html.unescape(m.get("body") or "")[:280], "user": (m.get("user") or {}).get("username"),
                           "model_prob": float(probs[i]) if probs is not None else None}
                           for i, (m, t) in enumerate(list(zip(msgs, tags))[:8])],
                "source": f"https://stocktwits.com/symbol/{ticker.upper()}"}
    return _cached(f"st:{ticker}", 600, fetch)


def headlines(company: str, ticker: str, n: int = 12) -> dict:
    def fetch():
        q = f'"{company}" OR "{ticker}" stock'
        r = http.get("https://news.google.com/rss/search", params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"},
                     headers=UA, retries=1)
        root = etree.fromstring(r.content, parser=etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
        items = []
        for it in root.iterfind(".//item"):
            pub = it.findtext("pubDate")
            try:
                when = parsedate_to_datetime(pub).strftime("%Y-%m-%d %H:%M UTC") if pub else None
            except (TypeError, ValueError):
                when = None
            items.append({"title": (it.findtext("title") or "").strip(), "link": it.findtext("link"),
                          "source": it.findtext("source"), "published": when, "_ts": parsedate_to_datetime(pub).timestamp() if pub else 0})
        items.sort(key=lambda x: -x["_ts"])
        for x in items:
            x.pop("_ts")
        return {"available": bool(items), "items": items[:n], "query": q, "source": "Google News RSS"}
    return _cached(f"hl:{ticker}", 900, fetch)
