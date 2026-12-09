"""Point-in-time shares outstanding and book equity from SEC XBRL company facts.

Every value keeps the date it was FILED with the SEC; it is only used from the
next day on, so peer-group assignments never see numbers before they were public.

    shares: dei:EntityCommonStockSharesOutstanding (cover page of each 10-K/10-Q;
            share classes reported in the same filing are summed), falling back to
            us-gaap:CommonStockSharesOutstanding.
    book:   us-gaap:StockholdersEquity, falling back to the version including
            non-controlling interests.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .. import config, http

log = logging.getLogger(__name__)
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
CACHE = config.CACHE / "facts"
OUT = config.PROCESSED / "fundamentals.parquet"
FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F", "10-KT", "10-QT")


def _points(facts: dict, ns: str, concept: str, unit: str) -> list[dict]:
    return facts.get(ns, {}).get(concept, {}).get("units", {}).get(unit, [])


def parse(cik: int, js: dict) -> pd.DataFrame:
    f = js.get("facts", {})
    rows = []
    sh = _points(f, "dei", "EntityCommonStockSharesOutstanding", "shares") or \
        _points(f, "us-gaap", "CommonStockSharesOutstanding", "shares")
    if sh:
        d = pd.DataFrame(sh)
        d = d[d.form.isin(FORMS)] if "form" in d else d
        if len(d):
            # one value per filing: sum classes reported for the same date in that filing
            d = d.groupby(["accn", "end"], as_index=False).agg(val=("val", "sum"), filed=("filed", "first"))
            d = d.sort_values("end").groupby("accn", as_index=False).last()
            rows.append(d.assign(item="shares"))
    for concept in ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"):
        be = _points(f, "us-gaap", concept, "USD")
        if be:
            d = pd.DataFrame(be)
            d = d[d.form.isin(FORMS)] if "form" in d else d
            if len(d):
                # balance at the latest period end reported in each filing
                d = d.sort_values("end").groupby("accn", as_index=False).last()[["accn", "end", "val", "filed"]]
                rows.append(d.assign(item="book"))
                break
    if not rows:
        return pd.DataFrame(columns=["cik", "item", "end", "filed", "val"])
    out = pd.concat(rows, ignore_index=True)[["item", "end", "filed", "val"]].assign(cik=cik)
    out["end"] = pd.to_datetime(out["end"], errors="coerce")
    out["filed"] = pd.to_datetime(out["filed"], errors="coerce")
    return out.dropna(subset=["end", "filed", "val"])


def fetch(cik: int) -> pd.DataFrame | None:
    p = CACHE / f"{cik}.parquet"
    if p.exists():
        return pd.read_parquet(p)
    try:
        r = http.get(FACTS_URL.format(cik=int(cik)), ok_404=True)
        df = parse(int(cik), r.json()) if r is not None else pd.DataFrame(columns=["cik", "item", "end", "filed", "val"])
    except Exception as e:  # one bad company never stops the run; it is simply missing
        log.warning("facts %s failed: %s", cik, e)
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    df.to_parquet(p, index=False)
    return df


def build(ciks: list[int], workers: int = 6) -> pd.DataFrame:
    parts, done = [], 0
    with ThreadPoolExecutor(workers) as ex:
        for df in ex.map(fetch, sorted(set(int(c) for c in ciks))):
            done += 1
            if df is not None and len(df):
                parts.append(df)
            if done % 500 == 0:
                log.info("company facts %d/%d", done, len(set(ciks)))
    out = pd.concat(parts, ignore_index=True)
    out.to_parquet(OUT, index=False)
    log.info("fundamentals: %d rows, %d companies", len(out), out.cik.nunique())
    return out


def load() -> pd.DataFrame:
    return pd.read_parquet(OUT)
