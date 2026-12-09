"""Bloomberg Excel templates + loader for prices of issuers with no free price history (mostly delisted).

No Bloomberg API is used. `make_workbooks()` writes .xlsx files whose formulas (BDP/BDH, Bloomberg Excel add-in)
pull total-return prices on a Terminal; someone opens them there, refreshes, saves them into data/bloomberg/prices/,
and `ingest()` turns them into ordinary price files that prices.py / returns.py read like any other symbol.

Scope: only issuers with insider events that have no free prices, and only ~3 months around each event (35 days
before to 100 days after: enough for the liquidity screen and the 60-trading-day primary horizon), plus SPY over
each workbook's span. Longer horizons for these issuers are masked as missing, never guessed.

Identifiers: a dead ticker can be re-used by another company, so each issuer is resolved to a Bloomberg global ID
(BDP "ID_BB_GLOBAL") from its CUSIP where 13F filings give one, else from its last ticker; the workbook also pulls
Bloomberg's NAME so the loader can reject a lookup that resolved to a different company.

Licence: raw Bloomberg files stay in data/bloomberg/ (git-ignored); only computed results are committed.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config

log = logging.getLogger(__name__)
DIR = config.BLOOMBERG_DIR / "prices"
TEMPLATE_DIR = config.BLOOMBERG_DIR / "templates" / "prices"
WINDOWS_PATH = config.PROCESSED / "bloomberg_price_windows.parquet"
PRE_DAYS, POST_DAYS = 35, 100
FIELDS = "TOT_RETURN_INDEX_GROSS_DVDS,PX_LAST,PX_VOLUME"
BLOCK = 4  # columns per data block: date, total-return index, price, volume
SYMBOL_PREFIX = "BBG-"

INSTRUCTIONS = [
    "Follow the Smart Money? - Bloomberg price pull ({name})",
    "",
    "Purpose: total-return prices for companies that have no free price history (mostly delisted), only around",
    "the dates their insiders traded. Nothing needs typing: every identifier and date was generated from the",
    "project's data.",
    "",
    "1. Open this workbook on a Bloomberg Terminal with the Bloomberg Excel add-in loaded.",
    "2. Bloomberg ribbon -> Refresh Workbook (or Ctrl+Alt+Shift+R). Wait until no cell shows '#N/A Requesting'.",
    "3. Check the Tickers tab: column G (Bloomberg ID) and H (Bloomberg name) should be filled for most rows.",
    "   '#N/A Invalid Security' is expected for some dead companies and is handled.",
    "4. Save as .xlsx (keep the file name) into data/bloomberg/prices/ in the project.",
    "5. Run:  python -m smartmoney.pipeline bloomberg",
    "",
    "Data use: this file will contain Bloomberg data. Do not commit it or share it; the folder is git-ignored.",
    "Batch size: {n} issuers, {w} windows, about {cells:,} data points (check against your data limit).",
]


def _issuer_windows(ev: pd.DataFrame) -> pd.DataFrame:
    """Merge each issuer's [event-PRE, event+POST] windows that overlap."""
    rows = []
    for cik, g in ev.groupby("issuer_cik"):
        d = np.sort(g.filing_date.values.astype("datetime64[D]"))
        s, e = d[0] - np.timedelta64(PRE_DAYS, "D"), d[0] + np.timedelta64(POST_DAYS, "D")
        for x in d[1:]:
            if x - np.timedelta64(PRE_DAYS, "D") <= e:
                e = max(e, x + np.timedelta64(POST_DAYS, "D"))
            else:
                rows.append((cik, s, e))
                s, e = x - np.timedelta64(PRE_DAYS, "D"), x + np.timedelta64(POST_DAYS, "D")
        rows.append((cik, s, e))
    w = pd.DataFrame(rows, columns=["issuer_cik", "start", "end"])
    w["start"], w["end"] = pd.to_datetime(w.start), pd.to_datetime(w.end)
    return w


def target_issuers() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Issuers whose insider events have no free price, with lookup keys, and their windows."""
    e = pd.read_parquet(config.PROCESSED / "insider_events_priced.parquet",
                        columns=["issuer_cik", "issuer_name", "issuer_symbol", "filing_date", "has_price", "side",
                                 "group", "ceo_cfo_value"])
    e = e[~e.has_price & (e.filing_date >= pd.Timestamp(config.EVENT_START))]
    # the events that feed signals: open-market buys and CEO/CFO sales
    e = e[(e.side == "buy") | (e.ceo_cfo_value.fillna(0) >= 1_000_000)]
    iss = e.sort_values("filing_date").groupby("issuer_cik").agg(
        issuer_name=("issuer_name", "last"), last_symbol=("issuer_symbol", "last"),
        first_event=("filing_date", "min"), n_events=("filing_date", "size")).reset_index()
    cm = pd.read_parquet(config.PROCESSED / "f13_cusip_map.parquet", columns=["cusip", "issuer_cik", "max_holders"])
    cm = cm.dropna(subset=["issuer_cik"]).sort_values("max_holders", ascending=False).drop_duplicates("issuer_cik")
    iss["cusip"] = iss.issuer_cik.map(cm.set_index(cm.issuer_cik.astype("int64")).cusip)
    sym = iss.last_symbol.fillna("").str.upper().str.replace(r"[^A-Z0-9.]", "", regex=True)
    iss["lookup"] = np.where(iss.cusip.notna(), "/cusip/" + iss.cusip.fillna(""), sym + " US Equity")
    iss.loc[iss.cusip.isna() & (sym == ""), "lookup"] = None
    iss = iss.dropna(subset=["lookup"]).sort_values("first_event").reset_index(drop=True)
    return iss, _issuer_windows(e[e.issuer_cik.isin(iss.issuer_cik)])


def make_workbooks(batch: int | None = None, out_dir: Path | None = None) -> list[Path]:
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    batch = batch or config.BLOOMBERG_BATCH
    out_dir = out_dir or TEMPLATE_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    iss, win = target_issuers()
    paths = []
    for b, lo in enumerate(range(0, len(iss), batch)):
        part = iss.iloc[lo:lo + batch].reset_index(drop=True)
        w = win[win.issuer_cik.isin(part.issuer_cik)].sort_values(["issuer_cik", "start"]).reset_index(drop=True)
        name = f"ftsm_prices_{b + 1:03d}.xlsx"
        wb = Workbook()
        ins = wb.active
        ins.title = "Instructions"
        cells = int(((w.end - w.start).dt.days * 0.7 * 3).sum())
        for i, line in enumerate(INSTRUCTIONS, 1):
            ins.cell(i, 1, line.format(name=name, n=len(part), w=len(w), cells=cells))
        tk = wb.create_sheet("Tickers")
        tk.append(["row", "issuer_cik", "issuer_name", "last_symbol", "cusip", "lookup", "bbg_id", "bbg_name",
                   "first_event", "n_events"])
        row_of = {}
        for i, r in part.iterrows():
            x = i + 2
            row_of[int(r.issuer_cik)] = x
            tk.append([i + 1, int(r.issuer_cik), r.issuer_name, r.last_symbol, r.cusip, r.lookup,
                       f'=BDP(F{x},"ID_BB_GLOBAL")', f'=BDP(F{x},"NAME")', r.first_event.date().isoformat(),
                       int(r.n_events)])
        ds = wb.create_sheet("Data")
        for k, r in w.iterrows():
            c = k * BLOCK + 1
            ds.cell(1, c, "issuer_cik"), ds.cell(1, c + 1, int(r.issuer_cik))
            ds.cell(2, c, "start"), ds.cell(2, c + 1, r.start.date().isoformat())
            ds.cell(3, c, "end"), ds.cell(3, c + 1, r.end.date().isoformat())
            ds.cell(4, c, f'=BDH("/bbgid/"&Tickers!G{row_of[int(r.issuer_cik)]},"{FIELDS}","{r.start:%Y%m%d}",'
                          f'"{r.end:%Y%m%d}","Dts=S","Dir=V","Days=T","Fill=-")')
            ds.column_dimensions[get_column_letter(c)].width = 11
        sp = wb.create_sheet("SPY")
        s0, s1 = w.start.min(), w.end.max()
        sp.cell(1, 1, "issuer_cik"), sp.cell(1, 2, "SPY")
        sp.cell(2, 1, "start"), sp.cell(2, 2, s0.date().isoformat())
        sp.cell(3, 1, "end"), sp.cell(3, 2, s1.date().isoformat())
        sp.cell(4, 1, f'=BDH("SPY US Equity","{FIELDS}","{s0:%Y%m%d}","{s1:%Y%m%d}","Dts=S","Dir=V","Days=T","Fill=-")')
        p = out_dir / name
        wb.save(p)
        paths.append(p)
    log.info("bloomberg price templates: %d workbooks, %d issuers, %d windows -> %s", len(paths), len(iss), len(win), out_dir)
    return paths


# ------------------------------------------------------------------ loader
def _blocks(ws) -> list[tuple[dict, pd.DataFrame]]:
    out = []
    c = 1
    while ws.cell(1, c).value == "issuer_cik":
        head = {"key": ws.cell(1, c + 1).value, "start": ws.cell(2, c + 1).value, "end": ws.cell(3, c + 1).value}
        rows, r = [], 4
        while True:
            v = ws.cell(r, c).value
            if v is None or (isinstance(v, str) and v.startswith("#N/A")) or (isinstance(v, str) and v.startswith("=")):
                break
            rows.append([v, ws.cell(r, c + 1).value, ws.cell(r, c + 2).value, ws.cell(r, c + 3).value])
            r += 1
        df = pd.DataFrame(rows, columns=["date", "tri", "px", "volume"])
        df["date"] = pd.to_datetime(df.date, errors="coerce")
        for k in ("tri", "px", "volume"):
            df[k] = pd.to_numeric(df[k], errors="coerce")
        out.append((head, df.dropna(subset=["date", "tri"]).sort_values("date")))
        c += BLOCK
    return out


def _tok(name) -> str:
    stop = {"the", "inc", "corp", "corporation", "co", "company", "holdings", "group", "ltd", "plc", "new"}
    toks = [t for t in re.split(r"[^a-z0-9]+", str(name).lower()) if t and t not in stop]
    return toks[0] if toks else ""


def read_workbook(path: Path) -> tuple[pd.DataFrame, dict[int, pd.DataFrame], pd.DataFrame | None]:
    """(tickers table with name check, {cik: price windows}, SPY) from one refreshed workbook."""
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=False)
    tk = pd.DataFrame(list(wb["Tickers"].values)[1:], columns=list(wb["Tickers"].values)[0])
    tk["issuer_cik"] = pd.to_numeric(tk.issuer_cik, errors="coerce").astype("Int64")
    tk["resolved"] = tk.bbg_id.astype(str).str.match(r"^BBG[0-9A-Z]{9}$")
    tk["name_ok"] = tk.resolved & np.array([_tok(a) == _tok(b) or _tok(b).startswith(_tok(a)) or _tok(a).startswith(_tok(b))
                                            for a, b in zip(tk.issuer_name, tk.bbg_name)], dtype=bool)
    data: dict[int, list] = {}
    for head, df in _blocks(wb["Data"]):
        if len(df):
            data.setdefault(int(head["key"]), []).append(df.assign(win_start=pd.Timestamp(head["start"]),
                                                                   win_end=pd.Timestamp(head["end"])))
    spy = _blocks(wb["SPY"])[0][1] if "SPY" in wb.sheetnames and _blocks(wb["SPY"]) else None
    return tk, {k: pd.concat(v, ignore_index=True) for k, v in data.items()}, spy


def available() -> bool:
    if config.BLOOMBERG == "off":
        return False
    return any(DIR.glob("*.xlsx"))


def ingest() -> pd.DataFrame:
    """Turn refreshed workbooks into price files `BBG-<cik>` and a window table. Returns the issuer table."""
    from . import prices
    if not available():
        log.info("bloomberg prices: no workbooks in %s (switch=%s); nothing to ingest", DIR, config.BLOOMBERG)
        return pd.DataFrame()
    issuers, wins = [], []
    prices.PRICE_DIR.mkdir(parents=True, exist_ok=True)
    for p in sorted(DIR.glob("*.xlsx")):
        tk, data, _ = read_workbook(p)
        for r in tk.itertuples():
            cik = int(r.issuer_cik) if pd.notna(r.issuer_cik) else None
            df = data.get(cik)
            ok = bool(r.name_ok) and df is not None and len(df) >= 10
            issuers.append({"issuer_cik": cik, "workbook": p.name, "bbg_id": r.bbg_id if r.resolved else None,
                            "bbg_name": r.bbg_name, "issuer_name": r.issuer_name, "name_ok": bool(r.name_ok),
                            "n_days": 0 if df is None else int(len(df)), "used": ok})
            if not ok:
                continue
            df = df.drop_duplicates("date").sort_values("date")
            out = pd.DataFrame({"date": df.date, "close": df.px, "adjclose": df.tri, "raw_close": df.px,
                                "volume": df.volume})
            out.to_parquet(prices.path(f"{SYMBOL_PREFIX}{cik}"), index=False)
            g = df.groupby(["win_start", "win_end"]).date.agg(first="min", last="max").reset_index()
            wins.append(g.assign(issuer_cik=cik))
    t = pd.DataFrame(issuers)
    if wins:
        w = pd.concat(wins, ignore_index=True)
        # A window whose data stops well before its end: the security stopped trading (delisted) inside it.
        w["ended_inside"] = w["last"] < w.win_end - pd.Timedelta(days=10)
        w.to_parquet(WINDOWS_PATH, index=False)
    log.info("bloomberg prices: %d issuers read, %d usable", len(t), int(t.used.sum()) if len(t) else 0)
    return t


def apply_to_reconciliation(rec: pd.DataFrame) -> pd.DataFrame:
    """Give issuers without a usable free symbol their Bloomberg series (if ingested)."""
    from . import prices
    if config.BLOOMBERG == "off" or not WINDOWS_PATH.exists():
        return rec
    have = set(pd.read_parquet(WINDOWS_PATH, columns=["issuer_cik"]).issuer_cik.astype(int))
    m = ~rec.usable.fillna(False).astype(bool) & rec.issuer_cik.isin(have)
    m &= rec.issuer_cik.map(lambda c: prices.path(f"{SYMBOL_PREFIX}{int(c)}").exists())
    rec = rec.copy()
    rec.loc[m, "yahoo_symbol"] = SYMBOL_PREFIX + rec.loc[m, "issuer_cik"].astype(int).astype(str)
    rec.loc[m, "symbol_method"] = "bloomberg"
    rec.loc[m, "usable"] = True
    return rec


def mask_windows(ev: pd.DataFrame, horizons=config.HORIZONS) -> pd.DataFrame:
    """Bloomberg series exist only inside their windows: void anything that would read across a window edge.

    Horizons whose exit falls after the window end are set missing unless the security stopped trading inside
    the window (then hold-to-last is the real delisting outcome); look-backs longer than the window are voided."""
    if "yahoo_symbol" not in ev or not WINDOWS_PATH.exists():
        return ev
    bb = ev.yahoo_symbol.fillna("").str.startswith(SYMBOL_PREFIX) & ev.entry_date.notna()
    if not bb.any():
        return ev
    w = pd.read_parquet(WINDOWS_PATH)
    ev = ev.copy()
    sub = ev.loc[bb, ["issuer_cik", "entry_date"]].reset_index()
    sub["issuer_cik"] = sub.issuer_cik.astype(int)
    m = sub.merge(w, on="issuer_cik")
    m = m[(m.entry_date >= m["first"]) & (m.entry_date <= m["last"])].drop_duplicates("index").set_index("index")
    ends = m["last"].reindex(ev.index)
    ended = m["ended_inside"].reindex(ev.index).fillna(False).astype(bool)
    for h in horizons:
        exit_d = ev["entry_date"] + pd.offsets.BDay(h)
        bad = bb & (ends.isna() | ((exit_d > ends) & ~ended))
        for col in (f"ret_{h}", f"exc_{h}", f"exc_iwm_{h}", f"exc_beta_{h}"):
            if col in ev:
                ev.loc[bad, col] = np.nan
    for col in ("prior_ret_60d", "prior_ret_250d", "beta"):
        if col in ev:
            ev.loc[bb, col] = np.nan
    return ev
