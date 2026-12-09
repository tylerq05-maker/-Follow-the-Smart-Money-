"""Congressional stock trades (STOCK Act Periodic Transaction Reports).

House: the Clerk publishes a yearly index (``<YEAR>FD.zip``) of every financial-disclosure filing; FilingType
"P" rows are Periodic Transaction Reports. Electronically filed PTRs (DocID starting with "2") are text PDFs we
parse with ``pdftotext -raw``; paper filings are scanned images (DocID 8.../9...) and are skipped and counted.

Senate: the eFD search site (efdsearch.senate.gov) refuses this environment (HTTP 403), so Senate trades are
reported as unavailable rather than approximated.

Timing: a trade is public on its PTR *filing date* (members report within 30 days of notification, 45 of the
trade). That date, never the trade date, keys every event. Amounts are disclosed only as value bands, so each
row carries the band bounds and its midpoint.

Raw files are cached under data/raw/congress/: index zips, and the extracted text of each PTR (the PDF itself is
discarded after text extraction, which keeps the cache small).
"""
from __future__ import annotations

import io
import json
import logging
import re
import subprocess
import tempfile
import unicodedata
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from .. import config, http

log = logging.getLogger(__name__)

ROOT = config.RAW / "congress"
HOUSE = ROOT / "house"
REF = ROOT / "ref"
TRADES_PATH = config.PROCESSED / "congress_trades.parquet"
FILINGS_PATH = config.PROCESSED / "congress_filings.parquet"
INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
PTR_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc}.pdf"
FIRST_YEAR = 2012
SENATE_STATUS = ("unavailable: efdsearch.senate.gov returns HTTP 403 to this environment even after accepting "
                 "its terms, so Senate trades are not included")

# Leadership posts named in the study design (Speaker, floor leaders, whips).
LEADERSHIP_TITLES = {"Speaker of the House", "House Majority Leader", "House Minority Leader",
                     "House Majority Whip", "House Minority Whip"}

# Pre-specified committee -> industry (SIC range) map for "committee-relevant" trades. Only committees whose
# jurisdiction covers an identifiable set of listed industries are mapped; broad committees (Appropriations,
# Ways and Means, Budget, Rules, Oversight) are left out because everything would be "relevant".
COMMITTEE_SIC = {
    "Financial Services": [(6000, 6799)],
    "Energy and Commerce": [(1300, 1399), (2830, 2836), (2900, 2999), (3840, 3851), (4800, 4899), (4900, 4999),
                            (8000, 8099)],
    "Armed Services": [(3480, 3489), (3720, 3729), (3760, 3769), (3795, 3795), (3812, 3812)],
    "Agriculture": [(100, 999), (2000, 2099), (2870, 2879)],
    "Transportation and Infrastructure": [(1600, 1699), (4000, 4799)],
    "Natural Resources": [(1000, 1499), (2400, 2499)],
    "Science, Space, and Technology": [(3570, 3579), (3670, 3679), (3760, 3769), (7370, 7379)],
}
COMCODE = {"BA00": "Financial Services", "IF00": "Energy and Commerce", "AS00": "Armed Services",
           "AG00": "Agriculture", "PW00": "Transportation and Infrastructure", "II00": "Natural Resources",
           "SY00": "Science, Space, and Technology"}
# Periods with known House committee rosters: Stewart (MIT) assignments through the 115th Congress, and the
# Clerk's current roster from the 119th. The 116th-118th (2019-01-03 .. 2025-01-03) have no free roster here.
COMMITTEE_GAP = ("2019-01-03", "2025-01-03")

AMOUNT_BANDS = [1_001, 15_001, 50_001, 100_001, 250_001, 500_001, 1_000_001, 5_000_001, 25_000_001, 50_000_001]
LARGE_MIN = 50_001  # pre-registered "large purchase" floor (the $50,001-$100,000 band and above)

STATUS_RE = re.compile(r"^\s*(?:FILING\s+STATUS|F\s+S)\s*:", re.I)
ANNOT_RE = re.compile(r"^\s*(?:SUBHOLDING\s+OF|S\s+O|DESCRIPTION|D|COMMENTS?|C|LOCATION|L)\s*:", re.I)
TX_RE = re.compile(
    r"^(?:(?P<owner>SP|JT|DC)\s+)?(?P<asset>.*?)\s+(?P<type>P|S\s*\(partial\)|S|E)\s+"
    r"(?P<tdate>\d{1,2}/\d{1,2}/\d{4})\s+(?P<ndate>\d{1,2}/\d{1,2}/\d{4})\s+"
    r"(?P<amount>(?:Spouse/DC\s+)?Over\s+\$[\d,]+|\$[\d,]+\s*-\s*\$[\d,]+|\$[\d,]+\s*\+?)", re.S | re.I)
# Column-header and page-furniture lines (the header repeats on every page of a multi-page PTR).
HEADER_RE = re.compile(r"^\s*(?:ID\s+Owner\s+Asset.*|Type|Date(?:\s+Notification)?|Amount(?:\s+Cap\.)?.*|Cap\.|"
                       r"Gains\s*>|\$200\?|Filing ID #\d+|[a-z]|Page \d+ of \d+)\s*$", re.I)
TICKER_RE = re.compile(r"\(([A-Za-z][A-Za-z.\-]{0,6})\)")
CODE_RE = re.compile(r"\[([A-Za-z]{2})\]")
SECTION_END = re.compile(r"^\s*(?:ASSET\s+CLASS\s+DETAILS|I\s+V\s+D|\*\s*For the complete|INITIAL\s+PUBLIC|I\s+P\s+O\b)",
                         re.I)


# ------------------------------------------------------------------ index
def index(year: int) -> pd.DataFrame:
    """All House disclosure filings for one year from the Clerk's index (cached zip)."""
    p = HOUSE / "index" / f"{year}FD.zip"
    if not p.exists():
        r = http.get(INDEX_URL.format(year=year), ok_404=True)
        if r is None:
            return pd.DataFrame()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
    with zipfile.ZipFile(p) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".xml"))
        root = ET.fromstring(z.read(name))
    rows = [{c.tag: (c.text or "").strip() for c in m} for m in root.iter("Member")]
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["filing_date"] = pd.to_datetime(df["FilingDate"], format="%m/%d/%Y", errors="coerce")
    df["year"] = year
    return df.rename(columns={"Last": "last", "First": "first", "StateDst": "state_dst", "DocID": "doc_id",
                              "FilingType": "filing_type"})[
        ["doc_id", "filing_type", "last", "first", "state_dst", "filing_date", "year"]]


def ptr_filings(years: range) -> pd.DataFrame:
    df = pd.concat([index(y) for y in years], ignore_index=True)
    df = df[df.filing_type == "P"].drop_duplicates("doc_id").copy()
    df["electronic"] = df.doc_id.str.startswith("2")
    return df


# ------------------------------------------------------------------ PTR download + text
def _text_path(year: int, doc: str) -> Path:
    return HOUSE / "ptr" / str(year) / f"{doc}.txt"


def fetch_text(year: int, doc: str) -> str | None:
    p = _text_path(year, doc)
    if p.exists():
        return p.read_text()
    r = http.get(PTR_URL.format(year=year, doc=doc), ok_404=True, timeout=90)
    if r is None or not r.content.startswith(b"%PDF"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(r.content)
        f.flush()
        out = subprocess.run(["pdftotext", "-raw", f.name, "-"], capture_output=True, timeout=120)
    txt = out.stdout.decode("utf-8", "replace")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt)
    return txt


# ------------------------------------------------------------------ parsing
def _date(s: str):
    return pd.to_datetime(s, format="%m/%d/%Y", errors="coerce")


def parse_amount(s: str) -> tuple[float, float | None]:
    nums = [float(x.replace(",", "")) for x in re.findall(r"\$([\d,]+)", s)]
    if not nums:
        return np.nan, None
    if "over" in s.lower():
        return nums[0] + 1, None
    if len(nums) >= 2:
        return nums[0], nums[1]
    return nums[0], None


def midpoint(lo: float, hi: float | None) -> float:
    return lo if hi is None or not np.isfinite(hi) else (lo + hi) / 2


def parse_ptr(text: str) -> list[dict]:
    """Transactions from the text of one electronically filed House PTR."""
    lines = text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if re.match(r"^\s*Amount\b", ln, re.I))
    except StopIteration:
        return []
    # Skip trailing header cells ("Cap.", "Gains >", "$200?") of the newer layout.
    while start + 1 < len(lines) and re.match(r"^\s*(?:Cap\.|Gains\s*>|\$200\?)\s*$", lines[start + 1], re.I):
        start += 1
    out, buf, skip = [], [], False
    for ln in lines[start + 1:]:
        if SECTION_END.match(ln):
            break
        if HEADER_RE.match(ln):
            continue
        if STATUS_RE.match(ln):
            if buf:
                out.append(" ".join(buf))
            buf, skip = [], False
            continue
        if ANNOT_RE.match(ln):
            skip = True  # annotation lines belong to the previous transaction
            continue
        if skip and not (re.match(r"^\s*(?:SP|JT|DC)\s", ln, re.I) or TICKER_RE.search(ln) or
                         re.search(r"\d{1,2}/\d{1,2}/\d{4}", ln)):
            continue  # wrapped annotation text
        skip = False
        buf.append(ln.strip())
    if buf:
        out.append(" ".join(buf))
    rows = []
    for rec in out:
        m = TX_RE.search(rec)
        if not m:
            continue
        asset = re.sub(r"\s+", " ", m.group("asset")).strip()
        tick = TICKER_RE.findall(asset)
        code = CODE_RE.findall(asset)
        lo, hi = parse_amount(m.group("amount"))
        ttype = re.sub(r"\s+", " ", m.group("type"))
        ttype = ttype.upper()
        rows.append({"owner": (m.group("owner") or "SELF").upper(), "asset": asset,
                     "ticker": tick[-1].upper() if tick else None, "asset_code": code[-1].upper() if code else None,
                     "tx_type": "S (partial)" if ttype.startswith("S (") else ttype,
                     "trade_date": _date(m.group("tdate")), "notification_date": _date(m.group("ndate")),
                     "amount_lo": lo, "amount_hi": hi, "amount_mid": midpoint(lo, hi)})
    return rows


# ------------------------------------------------------------------ classification
_FUND = re.compile(r"\b(?:ETF|ETN|FUND|TRUST|SPDR|ISHARES|VANGUARD|INDEX|PORTFOLIO|UNIT INV)\b", re.I)
_OPTION = re.compile(r"\b(?:OPTION|CALLS?|PUTS?)\b|\bSTRIKE\b", re.I)
_BOND = re.compile(r"\b(?:BOND|NOTES?|DEBENTURE|TREASURY|MUNICIPAL|\d+(?:\.\d+)?\s?%)", re.I)


def classify(df: pd.DataFrame) -> pd.DataFrame:
    """Reason codes: every row keeps its record; `include` is True only for open-market common-stock buys/sells."""
    d = df.copy()
    code = d.asset_code.fillna("")
    a = d.asset.fillna("")
    kind = np.select(
        [code == "ST", code == "OP", code.isin(["EF", "MF"]), code.isin(["CS", "GS", "AB", "OI"]),
         code.ne("") & code.ne("ST"),
         a.str.contains(_OPTION), a.str.contains(_FUND), a.str.contains(_BOND)],
        ["stock", "option", "fund", "bond", "other", "option", "fund", "bond"], default="stock")
    d["asset_kind"] = kind
    d["side"] = np.where(d.tx_type == "P", "buy", np.where(d.tx_type.str.startswith("S"), "sell", "exchange"))
    reason = np.select(
        [d.tx_type == "E", kind == "option", kind == "fund", kind == "bond", kind == "other", d.ticker.isna()],
        ["EXCHANGE", "OPTION", "FUND_ETF", "BOND", "NON_EQUITY_ASSET", "NO_TICKER"], default="")
    d["exclude_reason"] = reason
    d["spouse"] = d.owner.eq("SP")
    d["owner_kind"] = d.owner.map({"SELF": "member", "SP": "spouse", "JT": "joint", "DC": "dependent"})
    d["lag_days"] = (d.filing_date - d.trade_date).dt.days
    bad = d.lag_days.isna() | (d.lag_days < 0) | (d.lag_days > 3 * 365)
    d.loc[(d.exclude_reason == "") & bad, "exclude_reason"] = "BAD_DATE"
    return d


# ------------------------------------------------------------------ members: identity, leadership, committees
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", s)


def _legislators() -> list[dict]:
    import yaml
    out = []
    for f in ("legislators-current.yaml", "legislators-historical.yaml"):
        p = REF / f
        if not p.exists():
            url = f"https://raw.githubusercontent.com/unitedstates/congress-legislators/main/{f}"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(http.get(url).content)
        out += yaml.safe_load(p.read_text())
    return out


def member_table() -> tuple[pd.DataFrame, pd.DataFrame]:
    """House terms (bioguide, last, state, district, start, end) and House leadership roles."""
    terms, roles = [], []
    for L in _legislators():
        bid, icpsr = L["id"].get("bioguide"), L["id"].get("icpsr")
        last = _norm(L["name"].get("last", ""))
        for t in L.get("terms", []):
            if t["type"] == "rep" and t["end"] >= "2011-01-01":
                terms.append({"bioguide": bid, "icpsr": icpsr, "last": last, "state": t["state"],
                              "district": int(t.get("district", 0) or 0), "start": t["start"], "end": t["end"],
                              "name": L["name"].get("official_full") or f"{L['name'].get('first')} {L['name'].get('last')}"})
        for r in L.get("leadership_roles", []):
            if r.get("chamber") == "house" and r["title"] in LEADERSHIP_TITLES:
                roles.append({"bioguide": bid, "title": r["title"], "start": r["start"], "end": r.get("end") or "2100-01-01"})
    T, R = pd.DataFrame(terms), pd.DataFrame(roles)
    for x in (T, R):
        x["start"], x["end"] = pd.to_datetime(x["start"]), pd.to_datetime(x["end"])
    return T, R


def match_members(f: pd.DataFrame, T: pd.DataFrame) -> pd.Series:
    """bioguide id for each filing: same state+district with a term covering the filing (+120 days grace)."""
    out = pd.Series(None, index=f.index, dtype=object)
    st = f.state_dst.str[:2]
    dist = pd.to_numeric(f.state_dst.str[2:], errors="coerce")
    last = f["last"].map(_norm)
    for i in f.index:
        c = T[(T.state == st[i]) & (T.start <= f.filing_date[i]) & (T.end + pd.Timedelta(days=120) >= f.filing_date[i])]
        if c.empty:
            continue
        hit = c[c["last"].map(lambda x: bool(x) and (x in last[i] or last[i] in x))]
        if hit.bioguide.nunique() > 1:
            hit = hit[hit.district == dist[i]]
        if hit.bioguide.nunique() == 1:
            out[i] = hit.bioguide.iloc[0]
        elif hit.empty:
            c2 = c[c.district == dist[i]]
            if c2.bioguide.nunique() == 1:
                out[i] = c2.bioguide.iloc[0]
    return out


def committee_table(T: pd.DataFrame) -> pd.DataFrame:
    """(bioguide, committee, start, end) for the mapped committees where a roster is available."""
    rows = []
    p = REF / "house_assignments_103-115-3.xls"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(http.get("http://web.mit.edu/cstewart/www/data/house_assignments_103-115-3.xls").content)
    x = pd.read_excel(p)
    x = x[x["Committee Name"].isin(COMMITTEE_SIC) & (x["Congress"] >= 112)]
    ic = T.dropna(subset=["icpsr"]).drop_duplicates("icpsr").set_index("icpsr")["bioguide"]
    x = x.assign(bioguide=pd.to_numeric(x["ID #"], errors="coerce").map(ic)).dropna(subset=["bioguide"])
    rows += [{"bioguide": b, "committee": c, "start": s0, "end": s1} for b, c, s0, s1 in
             zip(x.bioguide, x["Committee Name"], x["Date of Assignment"], x["Date of Termination"])]
    p = REF / "MemberData.xml"
    if not p.exists():
        p.write_bytes(http.get("https://clerk.house.gov/xml/lists/MemberData.xml").content)
    root = ET.fromstring(p.read_bytes())
    for m in root.iter("member"):
        b = m.findtext("member-info/bioguideID")
        for c in m.iter("committee"):
            name = COMCODE.get(c.get("comcode", ""))
            if b and name:
                rows.append({"bioguide": b, "committee": name, "start": pd.Timestamp(COMMITTEE_GAP[1]),
                             "end": pd.Timestamp("2027-01-03")})
    C = pd.DataFrame(rows)
    C["start"], C["end"] = pd.to_datetime(C["start"]), pd.to_datetime(C["end"]).fillna(pd.Timestamp("2019-01-03"))
    return C


# ------------------------------------------------------------------ issuers: ticker -> CIK -> SIC
def pit_ticker_map() -> pd.DataFrame:
    """Point-in-time symbol -> issuer CIK intervals from Form 4 filings (guards against reused tickers)."""
    from . import sec_insider_bulk as bulk
    tx = bulk.load(columns=["issuer_cik", "issuer_symbol", "filing_date"]).dropna()
    tx["sym"] = tx.issuer_symbol.str.strip().str.upper().str.replace(".", "-", regex=False).str.replace("/", "-", regex=False)
    return tx.groupby(["sym", "issuer_cik"]).filing_date.agg(first="min", last="max", n="size").reset_index()


def sic_codes(ciks) -> dict[int, int | None]:
    p = ROOT / "sic.json"
    cache = json.loads(p.read_text()) if p.exists() else {}
    todo = [int(c) for c in ciks if str(int(c)) not in cache]
    from .sec_reference import submissions

    def one(c):
        try:
            s = submissions(c).get("sic")
            return c, int(s) if s else None
        except Exception:  # noqa: BLE001 - a missing SIC only removes the trade from the committee test
            return c, None
    with ThreadPoolExecutor(4) as ex:
        for c, s in ex.map(one, todo):
            cache[str(c)] = s
    if todo:
        p.write_text(json.dumps(cache))
    return {int(k): v for k, v in cache.items()}


def _first_token(name) -> str:
    stop = {"the", "inc", "corp", "co", "company", "holdings", "group", "class", "common", "stock", "new"}
    toks = [t for t in re.split(r"[^a-z0-9]+", str(name).lower()) if t and t not in stop]
    return toks[0] if toks else ""


def map_issuers(d: pd.DataFrame) -> pd.DataFrame:
    """Attach issuer CIK and price symbol.

    The CIK is the company that used the reported ticker *on the trade date* in its own Form 4 filings (point in
    time), falling back to today's SEC ticker table. A ticker later taken over by an unrelated company (owner at
    the trade date differs from the latest owner and the names differ) is excluded as TICKER_REUSED, because its
    price history would belong to the new company. The price symbol is the verified symbol for that CIK (so
    FB trades price off META's history)."""
    from ..research.universe import symbol_ciks
    from .sec_reference import load_reference, sec_ticker_table, yahoo_symbol
    d = d.copy()
    d["reported_symbol"] = d.ticker.map(yahoo_symbol)
    pit = pit_ticker_map()
    names = load_reference().set_index("issuer_cik")["issuer_name"]
    m = d.reset_index()[["index", "reported_symbol", "trade_date", "asset"]].merge(pit, left_on="reported_symbol", right_on="sym")
    m = m[(m.trade_date >= m["first"] - pd.Timedelta(days=730)) & (m.trade_date <= m["last"] + pd.Timedelta(days=730))]
    inside = (m.trade_date >= m["first"]) & (m.trade_date <= m["last"])
    m["gap"] = np.where(inside, pd.Timedelta(0), np.minimum((m.trade_date - m["first"]).abs(), (m.trade_date - m["last"]).abs()))
    # Several filers can share a symbol at once (stray symbols in other companies' Form 4s): prefer the one whose
    # name matches the asset the member described, then the nearest interval, then the most filings.
    m["name_ok"] = [_first_token(names.get(c, "")) == _first_token(a) for c, a in zip(m.issuer_cik, m.asset)]
    m = m.sort_values(["index", "name_ok", "gap", "n"], ascending=[True, False, True, False])
    d["pit_cik"] = m.drop_duplicates("index").set_index("index")["issuer_cik"].reindex(d.index)
    big = pit[pit.n >= 5]
    latest = big.sort_values("last").drop_duplicates("sym", keep="last").set_index("sym")["issuer_cik"]
    cur = sec_ticker_table().assign(sym=lambda x: x.ticker.map(yahoo_symbol)).drop_duplicates("sym").set_index("sym")
    d["issuer_cik"] = d.pit_cik.fillna(d.reported_symbol.map(cur["cik"]))
    d["cik_source"] = np.where(d.pit_cik.notna(), "form4_pit", np.where(d.issuer_cik.notna(), "sec_current", "none"))
    owner_now = d.reported_symbol.map(latest)
    tok = lambda c: _first_token(names.get(c, "")) if pd.notna(c) else ""
    def differ(a, b):
        ta, tb = tok(a), tok(b)
        return bool(ta and tb and not (ta.startswith(tb) or tb.startswith(ta)))
    # Flag only when the trade-date owner disagrees with BOTH the latest filer of the symbol and the company
    # whose price history we verified for it (single stray Form 4 symbols then cannot trigger a false flag).
    price_owner = d.reported_symbol.map(symbol_ciks().set_index("yahoo_symbol")["cik"])
    reused = (d.pit_cik.notna() & owner_now.notna() & (d.pit_cik != owner_now)
              & np.array([differ(a, b) for a, b in zip(d.pit_cik, owner_now)], dtype=bool)
              & (price_owner.isna() | ((price_owner != d.pit_cik)
                 & np.array([differ(a, b) if pd.notna(b) else True for a, b in zip(d.pit_cik, price_owner)], dtype=bool))))
    # Price symbol: the reported ticker when we hold its history; otherwise the verified symbol of the same
    # CIK (renames such as FB -> META), downloaded later if still missing.
    from . import prices
    sym_of = symbol_ciks().drop_duplicates("cik").set_index("cik")["yahoo_symbol"]
    have = d.reported_symbol.map(lambda x: isinstance(x, str) and prices.path(x).exists())
    d["yahoo_symbol"] = np.where(have, d.reported_symbol, d.issuer_cik.map(sym_of).fillna(d.reported_symbol))
    # Reused ticker: price the company actually traded via its own verified symbol (IR in Feb 2020 -> TT);
    # exclude only when that company has no price history of its own.
    alt = d.pit_cik.map(sym_of)
    d.loc[reused & alt.notna(), "yahoo_symbol"] = alt[reused & alt.notna()]
    d["ticker_reused"] = reused
    ok = d.exclude_reason == ""
    d.loc[ok & d.issuer_cik.isna(), "exclude_reason"] = "UNMAPPED_TICKER"
    d.loc[(d.exclude_reason == "") & reused & alt.isna(), "exclude_reason"] = "TICKER_REUSED"
    return d


# ------------------------------------------------------------------ build
def build(years: range | None = None, workers: int = 6) -> pd.DataFrame:
    years = years or range(FIRST_YEAR, pd.Timestamp.now().year + 1)
    f = ptr_filings(years)
    el = f[f.electronic]
    log.info("House PTRs %s-%s: %d filed, %d electronic, %d scanned (skipped)", years[0], years[-1], len(f),
             len(el), (~f.electronic).sum())

    def one(r):
        try:
            return r.doc_id, fetch_text(r.year, r.doc_id)
        except Exception as e:  # noqa: BLE001
            log.warning("PTR %s failed: %s", r.doc_id, e)
            return r.doc_id, None
    texts = {}
    with ThreadPoolExecutor(workers) as ex:
        for i, (doc, t) in enumerate(ex.map(one, el.itertuples())):
            texts[doc] = t
            if i % 500 == 0:
                log.info("  PTR text %d/%d", i, len(el))
    rows, fstat = [], []
    for r in el.itertuples():
        t = texts.get(r.doc_id)
        tx = parse_ptr(t) if t else []
        fstat.append({"doc_id": r.doc_id, "fetched": t is not None, "n_tx": len(tx)})
        for x in tx:
            x.update(doc_id=r.doc_id, filing_date=r.filing_date, last=r.last, first=r.first, state_dst=r.state_dst)
            rows.append(x)
    f = f.merge(pd.DataFrame(fstat), on="doc_id", how="left")
    T, Rl = member_table()
    f["bioguide"] = match_members(f.reset_index(drop=True), T).values
    f.to_parquet(FILINGS_PATH, index=False)
    d = classify(pd.DataFrame(rows))
    d = d.merge(f[["doc_id", "bioguide"]], on="doc_id", how="left")
    d = map_issuers(d)
    # leadership on the trade date
    d = d.reset_index(drop=True)
    lead = d[["bioguide", "trade_date"]].assign(row=np.arange(len(d))).merge(Rl, on="bioguide")
    lead = lead[(lead.trade_date >= lead.start) & (lead.trade_date < lead.end)]
    d["leadership_title"] = lead.drop_duplicates("row").set_index("row")["title"].reindex(d.index)
    # committee relevance (only where a roster exists for the trade date)
    C = committee_table(T)
    gap0, gap1 = map(pd.Timestamp, COMMITTEE_GAP)
    d["committee_known"] = d.bioguide.notna() & ((d.trade_date < gap0) | (d.trade_date >= gap1))
    sic = sic_codes(d.loc[d.exclude_reason == "", "issuer_cik"].dropna().unique())
    d["sic"] = d.issuer_cik.map(lambda c: sic.get(int(c)) if pd.notna(c) else None)
    cm = d[["bioguide", "trade_date", "sic"]].assign(row=np.arange(len(d))).merge(C, on="bioguide")
    cm = cm[(cm.trade_date >= cm.start) & (cm.trade_date < cm.end) & cm.sic.notna()]
    rel_mask = np.array([any(lo <= s <= hi for lo, hi in COMMITTEE_SIC[c]) for s, c in zip(cm.sic, cm.committee)],
                        dtype=bool)
    rel = cm[rel_mask].groupby("row").committee.agg(lambda x: "; ".join(sorted(set(x))))
    rel.index = d.index[rel.index.values]
    d["relevant_committee"] = rel.reindex(d.index)
    d["committee_relevant"] = d.relevant_committee.notna()
    d["include"] = d.exclude_reason == ""
    d.to_parquet(TRADES_PATH, index=False)
    log.info("congress trades: %d parsed rows, %d included", len(d), int(d.include.sum()))
    return d


def load() -> pd.DataFrame:
    return pd.read_parquet(TRADES_PATH)
