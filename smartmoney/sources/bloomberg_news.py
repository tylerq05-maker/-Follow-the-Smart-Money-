"""Bloomberg Excel templates + loader for daily news (and optional Twitter) volume and sentiment.

Universe: an S&P 1500-like, survivorship-free list built from project data: at each year-end the 1,500 largest
US stocks by market cap in our peer-group panel; a stock is pulled only for the years it qualified (plus a
182-day baseline before). This keeps delisted names in, which a current index constituent list would drop.

Fields (verify with FLDS on the Terminal; edit FIELDS if your entitlement names differ):
  NEWS_SENTIMENT_DAILY_AVG, NEWS_POS/NEG/NEUTRAL_SENTIMENT_COUNT  -> story count = pos + neg + neutral
  TWITTER_SENTIMENT_DAILY_AVG, TWITTER_POS/NEG_SENTIMENT_COUNT    (optional: make_workbooks(twitter=True))

Timing: Bloomberg computes a day's value from stories published that day, so the value for day d is treated as
public on d+1 (`public_date`), never on d.

When these files are present they become the main crowd-attention signal; Wikipedia page views remain the
fallback for tickers or periods Bloomberg does not cover.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config
from .bloomberg_prices import BLOCK, _blocks

log = logging.getLogger(__name__)
DIR = config.BLOOMBERG_DIR / "news"
TEMPLATE_DIR = config.BLOOMBERG_DIR / "templates" / "news"
DAILY_PATH = config.PROCESSED / "bloomberg_news_daily.parquet"
FIELDS = ["NEWS_SENTIMENT_DAILY_AVG", "NEWS_POS_SENTIMENT_COUNT", "NEWS_NEG_SENTIMENT_COUNT", "NEWS_NEUTRAL_SENTIMENT_COUNT"]
TWITTER_FIELDS = ["TWITTER_SENTIMENT_DAILY_AVG", "TWITTER_POS_SENTIMENT_COUNT", "TWITTER_NEG_SENTIMENT_COUNT"]
START = "2015-01-01"
TOP_N, BASELINE_DAYS = 1500, 182

INSTRUCTIONS = [
    "Follow the Smart Money? - Bloomberg news sentiment pull ({name})",
    "",
    "Purpose: daily news story counts and news sentiment (optionally Twitter) for a fixed large-cap universe.",
    "Tickers and dates were generated from the project's data; nothing needs typing.",
    "",
    "1. Open on a Bloomberg Terminal with the Excel add-in. 2. Refresh Workbook and wait for all cells.",
    "3. Check Tickers: bbg_name (column F) should match the company in column C.",
    "4. Save as .xlsx (same name) into data/bloomberg/news/. 5. Run: python -m smartmoney.pipeline bloomberg",
    "",
    "Fields: {fields}. If a field shows '#N/A Field Not Applicable', check FLDS for your entitlement's name.",
    "Data use: Bloomberg data. Do not commit or share; data/bloomberg/ is git-ignored.",
    "Batch: {n} tickers, about {cells:,} data points.",
]


def universe() -> pd.DataFrame:
    """(sym, start, end): years in which each stock was among the TOP_N largest at the prior year-end."""
    a = pd.read_parquet(config.PROCESSED / "char_bench_assign.parquet", columns=["sym", "f", "me"])
    a = a[a.f >= pd.Timestamp(START) - pd.DateOffset(years=1)]
    ye = a[a.f.dt.month == 12].copy()
    ye["rank"] = ye.groupby("f").me.rank(ascending=False)
    top = ye[ye["rank"] <= TOP_N]
    top = top.assign(start=top.f + pd.Timedelta(days=1) - pd.Timedelta(days=BASELINE_DAYS),
                     end=top.f + pd.DateOffset(years=1))
    rows = []
    for sym, g in top.sort_values("f").groupby("sym"):
        s, e = g.start.iloc[0], g.end.iloc[0]
        for s2, e2 in zip(g.start.iloc[1:], g.end.iloc[1:]):
            if s2 <= e:
                e = max(e, e2)
            else:
                rows.append((sym, s, e))
                s, e = s2, e2
        rows.append((sym, s, e))
    u = pd.DataFrame(rows, columns=["sym", "start", "end"])
    u["start"] = u.start.clip(lower=pd.Timestamp(START))
    u["end"] = u.end.clip(upper=pd.Timestamp.now().normalize())
    return u[u.end > u.start].reset_index(drop=True)


def make_workbooks(batch: int | None = None, twitter: bool = False, out_dir: Path | None = None) -> list[Path]:
    from openpyxl import Workbook
    from .sec_reference import sec_ticker_table
    from ..research.universe import symbol_ciks
    batch = batch or config.BLOOMBERG_NEWS_BATCH
    out_dir = out_dir or TEMPLATE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = FIELDS + (TWITTER_FIELDS if twitter else [])
    u = universe()
    names = symbol_ciks().set_index("yahoo_symbol").cik.map(sec_ticker_table().drop_duplicates("cik").set_index("cik")["name"])
    syms = sorted(u.sym.unique())
    paths = []
    for b, lo in enumerate(range(0, len(syms), batch)):
        part = syms[lo:lo + batch]
        w = u[u.sym.isin(part)].sort_values(["sym", "start"]).reset_index(drop=True)
        name = f"ftsm_news_{b + 1:03d}.xlsx"
        wb = Workbook()
        ins = wb.active
        ins.title = "Instructions"
        cells = int(((w.end - w.start).dt.days * len(fields)).sum())
        for i, line in enumerate(INSTRUCTIONS, 1):
            ins.cell(i, 1, line.format(name=name, n=len(part), cells=cells, fields=", ".join(fields)))
        tk = wb.create_sheet("Tickers")
        tk.append(["row", "symbol", "name", "lookup", "bbg_id", "bbg_name"])
        row_of = {}
        for i, s in enumerate(part):
            x = i + 2
            row_of[s] = x
            tk.append([i + 1, s, names.get(s), f"{s.replace('-', '/')} US Equity", f'=BDP(D{x},"ID_BB_GLOBAL")',
                       f'=BDP(D{x},"NAME")'])
        ds = wb.create_sheet("Data")
        width = len(fields) + 1
        for k, r in w.iterrows():
            c = k * width + 1
            ds.cell(1, c, "issuer_cik"), ds.cell(1, c + 1, r.sym)  # same header layout as the price workbooks
            ds.cell(2, c, "start"), ds.cell(2, c + 1, r.start.date().isoformat())
            ds.cell(3, c, "end"), ds.cell(3, c + 1, r.end.date().isoformat())
            ds.cell(4, c, f'=BDH("/bbgid/"&Tickers!E{row_of[r.sym]},"{",".join(fields)}","{r.start:%Y%m%d}",'
                          f'"{r.end:%Y%m%d}","Dts=S","Dir=V","Days=A","Fill=-")')
        wb.create_sheet("Meta").append(["fields"] + fields)
        p = out_dir / name
        wb.save(p)
        paths.append(p)
    log.info("bloomberg news templates: %d workbooks, %d tickers -> %s", len(paths), len(syms), out_dir)
    return paths


def available() -> bool:
    return config.BLOOMBERG != "off" and any(DIR.glob("*.xlsx"))


def read_workbook(path: Path) -> pd.DataFrame:
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    fields = list(next(wb["Meta"].values))[1:] if "Meta" in wb.sheetnames else FIELDS
    tk = pd.DataFrame(list(wb["Tickers"].values)[1:], columns=list(wb["Tickers"].values)[0])
    ok = set(tk[tk.bbg_id.astype(str).str.match(r"^BBG[0-9A-Z]{9}$")].symbol)
    ws, width, out, c = wb["Data"], len(fields) + 1, [], 1
    while ws.cell(1, c).value == "issuer_cik":
        sym, rows, r = ws.cell(1, c + 1).value, [], 4
        while True:
            v = ws.cell(r, c).value
            if v is None or (isinstance(v, str) and (v.startswith("#N/A") or v.startswith("="))):
                break
            rows.append([v] + [ws.cell(r, c + 1 + j).value for j in range(len(fields))])
            r += 1
        if sym in ok and rows:
            out.append(pd.DataFrame(rows, columns=["date"] + fields).assign(yahoo_symbol=sym))
        c += width
    if not out:
        return pd.DataFrame()
    d = pd.concat(out, ignore_index=True)
    d["date"] = pd.to_datetime(d.date, errors="coerce")
    for f in fields:
        d[f] = pd.to_numeric(d[f], errors="coerce")
    return d.dropna(subset=["date"])


def ingest() -> pd.DataFrame:
    if not available():
        log.info("bloomberg news: no workbooks in %s (switch=%s); Wikipedia stays the crowd signal", DIR, config.BLOOMBERG)
        return pd.DataFrame()
    d = pd.concat([read_workbook(p) for p in sorted(DIR.glob("*.xlsx"))], ignore_index=True)
    if d.empty:
        return d
    cnt = [c for c in ("NEWS_POS_SENTIMENT_COUNT", "NEWS_NEG_SENTIMENT_COUNT", "NEWS_NEUTRAL_SENTIMENT_COUNT") if c in d]
    d["stories"] = d[cnt].fillna(0).sum(axis=1)
    d["sentiment"] = d.get("NEWS_SENTIMENT_DAILY_AVG")
    if "TWITTER_SENTIMENT_DAILY_AVG" in d:
        d["twitter_sentiment"] = d["TWITTER_SENTIMENT_DAILY_AVG"]
        d["tweets"] = d[[c for c in ("TWITTER_POS_SENTIMENT_COUNT", "TWITTER_NEG_SENTIMENT_COUNT") if c in d]].fillna(0).sum(axis=1)
    d = d.drop_duplicates(["yahoo_symbol", "date"]).sort_values(["yahoo_symbol", "date"])
    d["public_date"] = d.date + pd.Timedelta(days=1)  # value for day d is known only after d ends
    keep = [c for c in ("yahoo_symbol", "date", "public_date", "stories", "sentiment", "tweets", "twitter_sentiment") if c in d]
    d[keep].to_parquet(DAILY_PATH, index=False)
    log.info("bloomberg news: %d ticker-days for %d tickers", len(d), d.yahoo_symbol.nunique())
    return d[keep]


def load() -> pd.DataFrame | None:
    if config.BLOOMBERG == "off" or not DAILY_PATH.exists():
        return None
    return pd.read_parquet(DAILY_PATH)


def attention_series(sym: str, news: pd.DataFrame | None) -> pd.Series | None:
    """Daily story counts indexed by the day they became public (calendar days, zeros filled)."""
    if news is None:
        return None
    g = news[news.yahoo_symbol == sym]
    if len(g) < 300:
        return None
    return g.set_index("public_date")["stories"].asfreq("D").fillna(0)
