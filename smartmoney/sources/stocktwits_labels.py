"""Collect Stocktwits messages with author-assigned Bullish/Bearish tags (labelled data).

Authors may tag their own message Bullish or Bearish when posting. Those tags are human labels
of the author's own intent, which makes them a natural validation set for a sentiment model:
no annotator has to guess what the author meant. Untagged messages are stored too (unlabelled).

    python -m smartmoney.pipeline stocktwits      # appends to data/raw/stocktwits/messages.parquet
"""
from __future__ import annotations

import html
import logging
import time

import pandas as pd

from .. import config, http

log = logging.getLogger(__name__)
PATH = config.RAW / "stocktwits" / "messages.parquet"
UA = {"User-Agent": "FollowTheSmartMoney/0.3 (academic research project)"}
SYMBOLS = [  # large caps, retail favourites, small/mid caps and ETFs: different vocabularies
    "AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "META", "GOOGL", "AMD", "NFLX", "INTC", "JPM", "BAC", "XOM", "OXY", "PFE",
    "DIS", "BA", "KO", "WMT", "COST", "GME", "AMC", "PLTR", "SOFI", "RIVN", "LCID", "NIO", "HOOD", "COIN", "MARA",
    "RIOT", "MSTR", "SMCI", "ARM", "AVGO", "MU", "SNAP", "UBER", "SHOP", "RBLX", "DKNG", "CVNA", "UPST", "AFRM",
    "BBAI", "SOUN", "IONQ", "RKLB", "ASTS", "OPEN", "CHPT", "PLUG", "FCEL", "TLRY", "SNDL", "SPCE", "NKLA", "BYND",
    "PTON", "CLOV", "WISH", "BB", "NOK", "F", "GM", "T", "VZ", "CCL", "AAL", "DAL", "SPY", "QQQ", "IWM", "TQQQ", "SQQQ",
    "ARKK", "SLV", "GLD", "USO", "TLT"]


def _fetch_symbol(sym: str, pages: int) -> list[dict]:
    rows, cursor = [], None
    for _ in range(pages):
        url = f"https://api.stocktwits.com/api/2/streams/symbol/{sym}.json"
        for attempt in range(4):
            try:
                r = http._session().get(url, params={"max": cursor} if cursor else None, headers=UA, timeout=30)
            except Exception:
                time.sleep(5)
                continue
            if r.status_code == 429:
                time.sleep(60 * (attempt + 1))
                continue
            break
        else:
            break
        if r.status_code != 200:
            break
        d = r.json()
        for m in d.get("messages", []):
            u = m.get("user") or {}
            rows.append({"id": int(m["id"]), "symbol": sym, "created_at": pd.Timestamp(m["created_at"]),
                         "user_id": u.get("id"), "username": u.get("username"),
                         "followers": u.get("followers"), "body": html.unescape(m.get("body") or ""),
                         "label": ((m.get("entities") or {}).get("sentiment") or {}).get("basic")})
        cursor = (d.get("cursor") or {}).get("max")
        if not (d.get("cursor") or {}).get("more") or not cursor:
            break
        time.sleep(1.0)
    return rows


def collect(pages: int = 6) -> pd.DataFrame:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    old = pd.read_parquet(PATH) if PATH.exists() else pd.DataFrame()
    new = []
    for i, s in enumerate(SYMBOLS):
        new += _fetch_symbol(s, pages)
        if i % 10 == 9:
            log.info("stocktwits: %d/%d symbols, %d messages", i + 1, len(SYMBOLS), len(new))
    df = pd.concat([old, pd.DataFrame(new)], ignore_index=True)
    df = df.drop_duplicates("id", keep="first").sort_values("created_at").reset_index(drop=True)
    df.to_parquet(PATH, index=False)
    log.info("stocktwits: %d messages stored, %d labelled (%s)", len(df), df.label.notna().sum(),
             df.label.value_counts().to_dict())
    return df


def load() -> pd.DataFrame:
    return pd.read_parquet(PATH)
