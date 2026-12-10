"""Per-ticker Reddit mentions and sentiment from the public Arctic Shift archive.

Reddit's own API refuses this environment and the full Pushshift dump files are unreachable, but the Arctic
Shift archive (a public mirror of Reddit posts) answers. We pull every post (title + body) from r/wallstreetbets,
r/stocks and r/investing (a subreddit with under MIN_MONTHS downloaded months is left out), cached by subreddit and month under data/raw/reddit/, and count per-ticker daily
mentions with rules that keep common-word tickers (IT, ALL, CAT, ...) from flooding the counts.

Timing: a post is public at its creation time (UTC). A day's count is complete only after that day ends, so the
value for day d is treated as public at the close of d+1 (the same convention as the Bloomberg news series).

Comments are not used: the archive search pages 100 records per request, and comments outnumber posts ~30:1.
"""
from __future__ import annotations

import logging
import shutil
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from .. import config, http

log = logging.getLogger(__name__)
ROOT = config.RAW / "reddit"
API = "https://arctic-shift.photon-reddit.com/api/posts/search"
SUBS = ("wallstreetbets", "stocks", "investing")
FIELDS = "id,created_utc,title,selftext,author,score,num_comments,link_flair_text"
FIRST_MONTH = "2012-01"
MENTIONS_PATH = config.PROCESSED / "reddit_mentions.parquet"
DAILY_PATH = config.PROCESSED / "reddit_daily.parquet"

# Tickers that are ordinary words, slang or finance acronyms: counted only as a $cashtag, or when the
# company's name also appears in the same post.
COMMON = set("""A AI ALL AM AN ANY ARE AT BE BIG BY CAN CAR CAT CEO CFO DD DO EV EAT EOD EPS ETF EVER FAST FOR FREE FUN
GDP GO GOOD HAS HE HOLD HOME HOPE HUGE IPO IS IT ITS JOB KEY LIFE LOVE LOW MAN ME MOM MOON NEW NEXT NICE NOW OK ON ONE
OPEN OR OUT PAY PLAY POST PUMP REAL RH RUN SAFE SAVE SEE SEC SELL SHE SO SUN TELL TIME TOO TWO UP US USA VERY WELL
WIN WORK YOLO YOU ATH IMO FOMO FUD HODL OTC IRA ROTH TLDR EDIT LOL WTF GAIN GAINS PUT PUTS CALL CALLS BUY TA PE PT
ALLY BOX CASH COST DOOR EYE FLY FOR GOLD HEAR JAN KIDS LAND MAIN MIND NICE ROCK SHIP SNOW TRUE WISH ZEN
RSI PSA IV OTM ITM DTE EOW EOY YTD CPI FED FOMC PEG ROI ROE FCF EBIT COO CTO ML API USD EUR UK EU NYSE FDA IRS LLC
OP FD GG ER AH PM BRO BULL BEAR RIP WSB TOS EDGE APP TECH PLAN PEAK PRO MAX LUV AWAY FIVE STAY BEST WELL""".split())
CASHTAG = re.compile(r"\$([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b")
CAPS = re.compile(r"(?<![A-Za-z$])([A-Z]{2,5})(?![A-Za-z])")


# ------------------------------------------------------------------ download
def _month_path(sub: str, month: str):
    return ROOT / sub / f"{month}.parquet"


def _page(sub: str, after: int, before: int) -> list:
    """One page of posts; the archive answers 'Timeout. Maybe slow down a bit' (HTTP 422) under load, so back off."""
    for attempt in range(8):
        try:
            r = http.get(API, params={"subreddit": sub, "after": after, "before": before, "limit": 100, "sort": "asc",
                                      "fields": FIELDS}, timeout=120, retries=2)
            return r.json().get("data") or []
        except RuntimeError as e:
            log.warning("reddit page %s %s retry %d: %s", sub, after, attempt, str(e)[:80])
            time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"reddit page failed repeatedly: {sub} {after}")


def fetch_month(sub: str, month: str) -> int:
    """All posts of one subreddit-month (cached; the current month is never cached as complete)."""
    p = _month_path(sub, month)
    start = pd.Timestamp(month + "-01")
    end = start + pd.offsets.MonthBegin(1)
    if p.exists():
        return -1
    rows, end_ts = [], int(end.timestamp())
    today = pd.Timestamp.now(tz=None).normalize()
    daydir = p.parent / (month + ".days")  # per-day cache so a restart loses minutes, not a whole month
    for day in pd.date_range(start, end, freq="D", inclusive="left"):  # one day per query keeps the archive fast
        dp = daydir / f"{day:%d}.json"
        if dp.exists():
            rows += json.loads(dp.read_text())
            continue
        day_rows = []
        after, before = int(day.timestamp()), min(int(day.timestamp()) + 86400, end_ts)
        while True:
            data = _page(sub, after, before)
            if not data:
                break
            day_rows += data
            nxt = max(int(x["created_utc"]) for x in data)
            if len(data) < 100 or nxt <= after:
                break
            after = nxt  # 'after' is exclusive; posts sharing the boundary second are de-duplicated below
        rows += day_rows
        if day + pd.Timedelta(days=1) < today:  # only finished days are cached
            daydir.mkdir(parents=True, exist_ok=True)
            dp.write_text(json.dumps(day_rows))
    df = pd.DataFrame(rows, columns=FIELDS.split(","))
    df = df.drop_duplicates("id")
    if end <= pd.Timestamp.now(tz=None).normalize().replace(day=1):  # only complete months are cached
        p.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(p, index=False)
        shutil.rmtree(daydir, ignore_errors=True)
    return len(df)


def fetch_all(workers: int = 3, subs: tuple | None = None) -> None:
    months = pd.period_range(FIRST_MONTH, pd.Timestamp.now().to_period("M") - 1, freq="M").astype(str)
    jobs = [(s, m) for s in (subs or SUBS) for m in months if not _month_path(s, m).exists()]
    log.info("reddit: %d subreddit-months to fetch", len(jobs))
    t0 = time.time()
    def safe(j):
        try:
            return fetch_month(*j)
        except Exception as e:  # noqa: BLE001 - a failed month is left uncached and retried on the next run
            log.warning("reddit month %s %s failed: %s", *j, str(e)[:120])
            return None
    with ThreadPoolExecutor(workers) as ex:
        for i, n in enumerate(ex.map(safe, jobs)):
            if i % 10 == 0:
                log.info("  reddit %d/%d months (%.0f min)", i, len(jobs), (time.time() - t0) / 60)


MIN_MONTHS = 24


def coverage() -> dict:
    """Per subreddit, the unbroken run of complete months from FIRST_MONTH; the study uses only the span all share."""
    months = pd.period_range(FIRST_MONTH, pd.Timestamp.now().to_period("M") - 1, freq="M").astype(str)
    out = {}
    for sub in SUBS:
        done = 0
        for m in months:
            if not _month_path(sub, m).exists():
                break
            done += 1
        out[sub] = {"first": months[0], "last": months[done - 1] if done else None, "months": done,
                    "complete": done == len(months)}
    # A subreddit with under MIN_MONTHS complete months is left out (reported as excluded) rather than
    # shrinking everyone's window to its few months.
    used = [s for s, v in out.items() if v["months"] >= MIN_MONTHS]
    for s, v in out.items():
        v["used"] = s in used
    lasts = [out[s]["last"] for s in used]
    end = min(lasts) if lasts else None
    return {"subs": out, "used": used, "excluded": [s for s in out if s not in used], "common_end_month": end,
            "common_end": str((pd.Period(end, "M") + 1).start_time.date()) if end else None}


def load_posts(sub: str | None = None) -> pd.DataFrame:
    parts = []
    for s in ([sub] if sub else SUBS):
        for f in sorted((ROOT / s).glob("*.parquet")):
            parts.append(pd.read_parquet(f).assign(subreddit=s))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# ------------------------------------------------------------------ mention detection
def universe() -> pd.DataFrame:
    """Listed US tickers with a price history, with a short company-name stem for context matching."""
    from ..research.universe import symbol_ciks
    from .sec_reference import load_reference, sec_ticker_table
    u = symbol_ciks()
    names = load_reference().set_index("issuer_cik")["issuer_name"]
    cur = sec_ticker_table().drop_duplicates("cik").set_index("cik")["name"]
    u["name"] = u.cik.map(cur).fillna(u.cik.map(names))
    u["ticker"] = u.yahoo_symbol.str.replace("-", ".")
    u["stem"] = u["name"].map(_stem)
    return u.dropna(subset=["ticker"]).drop_duplicates("ticker")


def _stem(name) -> str | None:
    stop = {"the", "inc", "corp", "corporation", "co", "company", "holdings", "group", "ltd", "plc", "class", "common",
            "new", "international", "technologies", "american", "first", "united", "national", "global"}
    toks = [t for t in re.split(r"[^a-z0-9]+", str(name).lower()) if t and t not in stop]
    return toks[0] if toks and len(toks[0]) >= 4 else None


def find_mentions(text: str, tickers: set, stems: dict) -> list[tuple[str, str]]:
    """(ticker, how) pairs found in one post. `how` is 'cashtag', 'caps' or 'context'."""
    out, low = {}, None
    for m in CASHTAG.finditer(text):
        t = m.group(1).upper()
        if t in tickers:
            out[t] = "cashtag"
    for m in CAPS.finditer(text):
        t = m.group(1)
        if t in out or t not in tickers:
            continue
        if t in COMMON or len(t) <= 2:
            st = stems.get(t)
            if isinstance(st, str) and st:
                low = low if low is not None else text.lower()
                if re.search(r"\b" + re.escape(st) + r"\b", low):
                    out[t] = "context"
            continue
        out[t] = "caps"
    return list(out.items())


def build_mentions() -> pd.DataFrame:
    """Post-level ticker mentions with model sentiment; then a daily per-ticker panel."""
    from ..research import sentiment
    u = universe()
    tickers = set(u.ticker)
    stems = {t: s for t, s in zip(u.ticker, u.stem) if isinstance(s, str)}
    sym = dict(zip(u.ticker, u.yahoo_symbol))
    rows = []
    for sub in SUBS:
        for f in sorted((ROOT / sub).glob("*.parquet")):
            p = pd.read_parquet(f)
            if p.empty:
                continue
            body = p.selftext.fillna("").where(~p.selftext.isin(["[removed]", "[deleted]"]), "")
            text = (p.title.fillna("") + "\n" + body.str.slice(0, 4000)).values
            for i, t in enumerate(text):
                ms = find_mentions(t, tickers, stems)
                if ms and len(ms) <= 10:  # >10 tickers = a list/screen dump, not a discussion of each
                    for tk, how in ms:
                        rows.append((p.id.iat[i], sub, int(p.created_utc.iat[i]), p.author.iat[i], tk, how,
                                     len(ms), int(p.score.iat[i] or 0)))
    m = pd.DataFrame(rows, columns=["id", "subreddit", "created_utc", "author", "ticker", "how", "n_tickers", "score"])
    m["ts"] = pd.to_datetime(m.created_utc, unit="s")
    m["date"] = m.ts.dt.normalize()
    m["yahoo_symbol"] = m.ticker.map(sym)
    cov = coverage()
    m = m[m.subreddit.isin(cov["used"])]
    if cov["common_end"]:  # only days every subreddit covers; later days would look like a drop in attention
        m = m[m.date < pd.Timestamp(cov["common_end"])]
    (MENTIONS_PATH.parent / "reddit_coverage.json").write_text(json.dumps(cov, indent=1))
    # sentiment on the post text (title + body) for single-ticker posts, where the stance is unambiguous
    texts = load_posts()[["id", "title", "selftext"]].drop_duplicates("id").set_index("id")
    single = m[m.n_tickers == 1].id.unique()
    tx = texts.reindex(single)
    prob = sentiment.score_messages((tx.title.fillna("") + " " + tx.selftext.fillna("").str.slice(0, 1000)).tolist())
    if prob is not None:
        m["bull_prob"] = m.id.map(pd.Series(prob, index=single))
    else:
        m["bull_prob"] = np.nan
    # de-duplicate reposts: same author + same ticker + same day counts once
    m = m.sort_values("ts").drop_duplicates(["author", "ticker", "date"]) if "author" in m else m
    m.loc[m.author.isin(["[deleted]", "AutoModerator"]) & (m.how != "cashtag"), "how"] = m.how
    m.to_parquet(MENTIONS_PATH, index=False)
    d = m.groupby(["yahoo_symbol", "date"]).agg(mentions=("id", "size"), authors=("author", "nunique"),
                                                bull_prob=("bull_prob", "mean"),
                                                n_scored=("bull_prob", "count")).reset_index()
    d["public_date"] = d.date + pd.offsets.BDay(1)  # day d's count is known after d ends
    d.to_parquet(DAILY_PATH, index=False)
    log.info("reddit: %d mentions across %d tickers", len(m), m.ticker.nunique())
    return d
