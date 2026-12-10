"""Phase 3 research (attention): do Wikipedia attention shocks predict returns?

Attention is not sentiment. A spike in page views says people are looking, not whether they are
buying, so the unconditional spike signal has NO pre-registered direction and is tested two-sided.
Directional hypotheses are only stated where the literature gives one:
  * attention after a sharp rally -> subsequent reversal (Barber & Odean 2008, attention-driven buying)
  * a slow, sustained rise in attention -> short-run price pressure (Da, Engelberg & Gao 2011)
Timing: views for UTC day d are treated as public on d + 1; entry is the close of the first
trading day after that.
"""
from __future__ import annotations

import json
import logging
import time

import numpy as np
import pandas as pd

from .. import config
from ..insiders.signals import Signal, apply_cooldown
from ..sources import factors, prices, sec_reference, wikipedia
from . import insider_study as E
from . import returns as R
from .stats import clustered_mean

log = logging.getLogger(__name__)
OUT = config.RESULTS / "crowd"
EVENTS_PATH = config.PROCESSED / "wiki_attention_events.parquet"
SIGNAL_EVENTS_PATH = config.PROCESSED / "crowd_signal_events.parquet"
SPIKE_RATIO, SPIKE_MIN_VIEWS, BASE_DAYS = 3.0, 1_000, 60
_T = lambda e: pd.Series(True, index=e.index)  # noqa: E731

SIGNALS: list[Signal] = [
    Signal("WIKI_SPIKE", "Attention spike (any)", 0, "attention", "wiki",
           f"Daily Wikipedia page views >= {SPIKE_RATIO:.0f}x the median of the prior {BASE_DAYS} days and >= "
           f"{SPIKE_MIN_VIEWS:,} views. No direction is assumed; tested two-sided.",
           "Attention measures interest, not sentiment.", _T),
    Signal("WIKI_SPIKE_RALLY", "Spike after a rally", -1, "attention", "wiki",
           "Attention spike following a >= 10% rise over the prior 5 trading days.",
           "Attention-grabbing winners attract uninformed buying that later reverses (Barber & Odean 2008).", _T),
    Signal("WIKI_SPIKE_SELLOFF", "Spike after a sell-off", 0, "attention", "wiki",
           "Attention spike following a >= 10% fall over the prior 5 trading days. No direction assumed.",
           "Separates news-driven attention on losers from attention on winners.", _T),
    Signal("WIKI_SPIKE_QUIET", "Spike without a price move", 0, "attention", "wiki",
           "Attention spike while the prior 5-day return is within ±5%.",
           "Attention not yet reflected in price — does price follow?", _T),
    Signal("WIKI_RISING", "Sustained attention build", 1, "attention", "wiki",
           "28-day average views >= 2x the prior 182-day average, with >= 500 views/day.",
           "Rising retail attention creates short-run buying pressure (Da, Engelberg & Gao 2011).", _T),
]
REDDIT_RATIO, REDDIT_MIN, REDDIT_AUTHORS, REDDIT_BASE = 8.0, 10, 5, 60
BULL_HI, BULL_LO, MIN_SCORED = 0.70, 0.40, 5
NEWS_RATIO, NEWS_MIN, NEWS_SENT = 3.0, 5, 0.25
SIGNALS += [
    Signal("REDDIT_SPIKE", "Reddit mention spike", 0, "attention", "reddit",
           f"Daily posts mentioning the ticker in the downloaded subreddits (r/wallstreetbets, r/stocks; r/investing only if fully downloaded) >= {REDDIT_RATIO:.0f}x the "
           f"median of the prior {REDDIT_BASE} days, with >= {REDDIT_MIN} posts from >= {REDDIT_AUTHORS} different authors. "
           "No direction assumed.", "Retail attention surges; does price follow or reverse?", _T),
    Signal("REDDIT_SPIKE_BULL", "Reddit spike, bullish posts", 1, "attention", "reddit",
           f"Reddit spike where the sentiment model's mean bullish probability over >= {MIN_SCORED} single-ticker posts "
           f"is >= {BULL_HI}. Tests 'the crowd is right'.", "Wisdom of crowds (Chen et al. 2014 on Seeking Alpha).", _T),
    Signal("REDDIT_SPIKE_BEAR", "Reddit spike, bearish posts", -1, "attention", "reddit",
           f"Reddit spike with mean bullish probability <= {BULL_LO}.", "If the crowd is informed, bearish surges precede declines.", _T),
    Signal("NEWS_SPIKE", "News story spike (Bloomberg)", 0, "attention", "news",
           f"Bloomberg daily story count >= {NEWS_RATIO:.0f}x its prior 60-day median and >= {NEWS_MIN} stories. "
           "Only when Bloomberg workbooks are present.", "News attention, measured directly.", _T),
    Signal("NEWS_POSITIVE", "Positive news spike (Bloomberg)", 1, "attention", "news",
           f"News spike with Bloomberg daily average sentiment >= {NEWS_SENT}.", "Good news drifts (Tetlock 2007).", _T),
    Signal("NEWS_NEGATIVE", "Negative news spike (Bloomberg)", -1, "attention", "news",
           f"News spike with Bloomberg daily average sentiment <= -{NEWS_SENT}.", "Bad news is under-reacted to.", _T),
]
REGISTRY = {s.key: s for s in SIGNALS}


def _spikes(daily: pd.DataFrame, value: str, ratio: float, minimum: float, base_days: int, extra=None) -> pd.DataFrame:
    """Spike days per symbol from a sparse daily panel (missing days = 0)."""
    rows = []
    for sym, g in daily.groupby("yahoo_symbol"):
        s = g.set_index("date")[value].asfreq("D").fillna(0)
        if len(s) < base_days:
            continue
        base = s.shift(1).rolling(base_days, min_periods=base_days // 2).median()
        r = s / base.clip(lower=1)
        hit = (r >= ratio) & (s >= minimum)
        if extra is not None:
            hit &= extra(g.set_index("date").reindex(s.index))
        d = s.index[hit.fillna(False).values]
        if len(d):
            gi = g.set_index("date").reindex(d)
            rows.append(pd.DataFrame({"yahoo_symbol": sym, "day": d, "views": s[d].values, "ratio": r[d].values,
                                      "baseline": base[d].values, **{c: gi[c].values for c in gi.columns
                                                                    if c in ("bull_prob", "n_scored", "sentiment", "authors")}}))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def _with_ids(ev: pd.DataFrame) -> pd.DataFrame:
    from .universe import symbol_ciks
    cik = symbol_ciks().set_index("yahoo_symbol")["cik"]
    ev["ticker"] = ev.yahoo_symbol.str.replace("-", ".")
    ev["filing_date"] = ev["day"] + pd.Timedelta(days=1)  # day d is public after d ends
    ev["issuer_cik"] = ev.yahoo_symbol.map(cik).fillna(-1).astype("int64")
    ev.loc[ev.issuer_cik < 0, "issuer_cik"] = -ev.loc[ev.issuer_cik < 0, "ticker"].map(lambda x: abs(hash(x)) % 10 ** 9)
    return ev


def reddit_events() -> pd.DataFrame:
    from ..sources import reddit
    if not reddit.DAILY_PATH.exists():
        return pd.DataFrame()
    d = pd.read_parquet(reddit.DAILY_PATH)
    ev = _spikes(d, "mentions", REDDIT_RATIO, REDDIT_MIN, REDDIT_BASE,
                 extra=lambda x: x["authors"].fillna(0) >= REDDIT_AUTHORS)
    return _with_ids(ev.assign(kind="reddit_spike", source="reddit")) if len(ev) else ev


def news_events() -> pd.DataFrame:
    from ..sources import bloomberg_news
    n = bloomberg_news.load()
    if n is None or n.empty:
        return pd.DataFrame()
    ev = _spikes(n, "stories", NEWS_RATIO, NEWS_MIN, 60)
    return _with_ids(ev.assign(kind="news_spike", source="news")) if len(ev) else ev


def attention_events() -> pd.DataFrame:
    m = wikipedia.ticker_articles()
    sec = sec_reference.sec_ticker_table().drop_duplicates("ticker").set_index("ticker")
    rows = []
    for t in m.ticker:
        v = wikipedia.load(t)
        if v is None or len(v) < 250:
            continue
        s = v.set_index("date")["views"].asfreq("D").fillna(0)
        base = s.shift(1).rolling(BASE_DAYS, min_periods=40).median()
        ratio = s / base.replace(0, np.nan)
        spike = (ratio >= SPIKE_RATIO) & (s >= SPIKE_MIN_VIEWS)
        m28 = s.rolling(28).mean()
        m182 = s.shift(28).rolling(182, min_periods=120).mean()
        rising = (m28 >= 2 * m182) & (m28 >= 500)
        for kind, mask in (("spike", spike), ("rising", rising)):
            d = s.index[mask.fillna(False).values]
            if len(d):
                rows.append(pd.DataFrame({"ticker": t, "day": d, "kind": kind, "views": s[d].values,
                                          "ratio": ratio[d].values, "baseline": base[d].values}))
    ev = pd.concat(rows, ignore_index=True)
    ev["filing_date"] = ev["day"] + pd.Timedelta(days=1)  # public the day after the UTC day closes
    ev["yahoo_symbol"] = ev["ticker"].map(sec_reference.yahoo_symbol)
    ev["issuer_cik"] = ev["ticker"].map(sec["cik"]).fillna(-1).astype("int64")
    ev.loc[ev.issuer_cik < 0, "issuer_cik"] = -ev.loc[ev.issuer_cik < 0, "ticker"].map(lambda x: abs(hash(x)) % 10 ** 9)
    return ev


def build_signals(ev: pd.DataFrame) -> pd.DataFrame:
    src = ev["source"] if "source" in ev else pd.Series("wiki", index=ev.index)
    out = []
    o = ev[ev.investable & (ev.filing_date >= pd.Timestamp(config.EVENT_START)) & (src != "wiki")]
    rs, ns = o[o.kind == "reddit_spike"], o[o.kind == "news_spike"]
    scored = rs.n_scored.fillna(0) >= MIN_SCORED if len(rs) else pd.Series(dtype=bool)
    for key, d in (("REDDIT_SPIKE", rs), ("REDDIT_SPIKE_BULL", rs[scored & (rs.bull_prob >= BULL_HI)] if len(rs) else rs),
                   ("REDDIT_SPIKE_BEAR", rs[scored & (rs.bull_prob <= BULL_LO)] if len(rs) else rs),
                   ("NEWS_SPIKE", ns), ("NEWS_POSITIVE", ns[ns.sentiment >= NEWS_SENT] if len(ns) else ns),
                   ("NEWS_NEGATIVE", ns[ns.sentiment <= -NEWS_SENT] if len(ns) else ns)):
        if len(d):
            d = d.sort_values("filing_date")
            out.append(d[apply_cooldown(d["filing_date"], d["issuer_cik"])].assign(signal=key))
    e = ev[ev.investable & (ev.filing_date >= "2016-01-01") & (src == "wiki")]
    sp, ri = e[e.kind == "spike"], e[e.kind == "rising"]
    for key, d in (("WIKI_SPIKE", sp), ("WIKI_SPIKE_RALLY", sp[sp.prior_ret_5d >= 0.10]),
                   ("WIKI_SPIKE_SELLOFF", sp[sp.prior_ret_5d <= -0.10]), ("WIKI_SPIKE_QUIET", sp[sp.prior_ret_5d.abs() <= 0.05]),
                   ("WIKI_RISING", ri)):
        d = d.sort_values("filing_date")
        out.append(d[apply_cooldown(d["filing_date"], d["issuer_cik"])].assign(signal=key))
    se = pd.concat(out, ignore_index=True)
    se["direction"] = se.signal.map(lambda k: REGISTRY[k].direction)
    se["event_id"] = se.signal + "-" + se.ticker + "-" + se.filing_date.dt.strftime("%Y%m%d")
    return se


def known_answers() -> dict:
    v = wikipedia.load("GME")
    if v is None:
        return {}
    s = v.set_index("date")["views"]
    base = s.shift(1).rolling(BASE_DAYS, min_periods=40).median()
    w = s["2021-01-15":"2021-02-10"]
    peak = w.idxmax()
    return {"gme_2021": {"peak_day": str(peak.date()), "peak_views": int(w.max()), "baseline": float(base[peak]),
                         "ratio": float(w.max() / base[peak]),
                         "series": [{"date": str(d.date()), "views": int(x), "baseline": float(base[d])}
                                    for d, x in s["2020-12-01":"2021-03-15"].items()]}}


def reddit_summary(ev: pd.DataFrame) -> dict:
    """Coverage, the GameStop 2021 known answer, and sentiment validation for the per-ticker Reddit data."""
    from ..sources import reddit, stocktwits_labels
    if not reddit.DAILY_PATH.exists():
        return {"status": "not built"}
    d = pd.read_parquet(reddit.DAILY_PATH)
    m = pd.read_parquet(reddit.MENTIONS_PATH, columns=["ticker", "how", "subreddit", "date"])
    out = {"days": int(d.date.nunique()), "first": str(d.date.min().date()), "last": str(d.date.max().date()),
           "tickers": int(d.yahoo_symbol.nunique()), "mentions": int(d.mentions.sum()),
           "by_rule": {k: int(v) for k, v in m.how.value_counts().items()},
           "by_subreddit": {k: int(v) for k, v in m.subreddit.value_counts().items()},
           "spike_days": int((ev.kind == "reddit_spike").sum()),
           "rules": "A ticker counts if written as a $cashtag, or in capitals as a word; tickers that are ordinary "
                    "words or 1-2 letters (IT, ALL, CAT, A ...) count only as a $cashtag or when the company's name is in "
                    "the same post. Posts naming more than 10 tickers are ignored; one author-ticker-day counts once."}
    g = d[d.yahoo_symbol == "GME"].set_index("date")["mentions"].asfreq("D").fillna(0)
    if len(g):
        base = g.shift(1).rolling(REDDIT_BASE, min_periods=30).median().clip(lower=1)
        w = g["2021-01-10":"2021-02-15"]
        if len(w):
            pk = w.idxmax()
            out["gme_2021"] = {"peak_day": str(pk.date()), "peak_mentions": int(w.max()), "baseline": _f(base[pk]),
                               "ratio": _f(w.max() / base[pk]),
                               "series": [{"date": str(x.date()), "mentions": int(v)} for x, v in g["2020-12-01":"2021-03-15"].items()]}
    # Validation 1: the classifier's accuracy on held-out Stocktwits self-labelled posts (the labelled data we have).
    sp = config.RESULTS / "sentiment" / "summary.json"
    if sp.exists():
        r = json.loads(sp.read_text())["results"]["all_test"]["model"]
        out["validation_stocktwits"] = {k: r.get(k) for k in ("n", "accuracy", "balanced_accuracy", "macro_f1")}
    # Validation 2: do Reddit's model scores agree with Stocktwits users' own tags for the same tickers and weeks?
    try:
        st = stocktwits_labels.load().dropna(subset=["label"])
        st["date"] = st.created_at.dt.tz_convert(None).dt.normalize()
        lo, hi = st.date.min(), st.date.max()
        a = st.groupby("symbol").agg(st_bull=("label", lambda x: (x == "Bullish").mean()), st_n=("label", "size"))
        rd = d[(d.date >= lo - pd.Timedelta(days=30)) & (d.date <= hi + pd.Timedelta(days=30))]
        if rd.empty:
            raise LookupError(f"no Reddit data overlaps the Stocktwits sample ({lo.date()} to {hi.date()}); "
                              f"Reddit coverage ends {d.date.max().date()}")
        rb = rd.assign(w=rd.n_scored).groupby("yahoo_symbol").apply(
            lambda x: pd.Series({"rd_bull": np.average(x.bull_prob.fillna(0), weights=x.w) if x.w.sum() else np.nan,
                                 "rd_n": x.w.sum()}), include_groups=False)
        j = a.join(rb, how="inner")
        j = j[(j.st_n >= 20) & (j.rd_n >= 10)]
        if len(j) >= 8:
            from scipy.stats import spearmanr
            rho, p = spearmanr(j.st_bull, j.rd_bull)
            out["validation_agreement"] = {"tickers": int(len(j)), "spearman": _f(rho), "p": _f(p),
                                           "window": [str(lo.date()), str(hi.date())]}
        else:
            out["validation_agreement"] = {"tickers": int(len(j)), "note": "too few tickers overlap the Stocktwits sample window"}
    except Exception as e:  # noqa: BLE001 - validation is reported, never fatal
        out["validation_agreement"] = {"error": str(e)[:200]}
    out["validation_note"] = ("The sentiment model is trained on Stocktwits posts whose authors tagged them Bullish or "
                              "Bearish; its held-out score is the validation. Reddit posts are longer and more sarcastic, so "
                              "accuracy on Reddit is likely lower; the agreement check compares the two crowds per ticker.")
    return out


def wsb_analysis(spy: R.Series, iwm: R.Series) -> dict:
    """WallStreetBets activity index and its lead-lag with small-cap returns (IWM minus SPY).

    Activity for UTC day d is aligned to the trading day after d (public on d + 1).
    """
    from statsmodels.tsa.stattools import grangercausalitytests
    from ..sources import wsb
    w = wsb.load().set_index("date")
    c = w["comments"]
    base = c.shift(1).rolling(60, min_periods=40).median()
    abn = np.log((c + 1) / (base + 1))
    weekly = w.resample("W").mean()
    peak = c["2021-01-15":"2021-02-15"].idxmax()
    px = pd.DataFrame({"spy": pd.Series(spy.adj, index=pd.to_datetime(spy.dates)),
                       "iwm": pd.Series(iwm.adj, index=pd.to_datetime(iwm.dates))}).pct_change()
    px["small_minus_large"] = px.iwm - px.spy
    a = abn.copy()
    a.index = a.index + pd.Timedelta(days=1)                      # public the next day
    a = a.reindex(px.index, method="ffill", limit=3)
    df = pd.concat([px.small_minus_large.rename("r"), a.rename("a")], axis=1).loc["2016":].dropna()
    lags = list(range(-10, 11))
    cc = [float(df.a.corr(df.r.shift(-k))) for k in lags]
    g1 = grangercausalitytests(df[["r", "a"]].values, maxlag=5)[5][0]["ssr_ftest"][1]   # activity -> returns
    g2 = grangercausalitytests(df[["a", "r"]].values, maxlag=5)[5][0]["ssr_ftest"][1]   # returns -> activity
    spikes = df[df.a >= np.log(3)]
    fwd = px.small_minus_large.rolling(20).sum().shift(-20)
    return {"series": {"dates": [d.strftime("%Y-%m-%d") for d in weekly.index],
                       "posts": [float(x) for x in weekly.posts], "comments": [float(x) for x in weekly.comments]},
            "known_answer": {"peak_day": str(peak.date()), "peak_comments": int(c[peak]), "baseline": float(base[peak]),
                             "ratio": float(c[peak] / base[peak])},
            "days": int(len(w)), "first": str(w.index.min().date()), "last": str(w.index.max().date()),
            "lags": lags, "xcorr": [_f(x) for x in cc], "n_days": int(len(df)),
            "granger_p": {"activity_to_smallcap_returns": _f(g1), "smallcap_returns_to_activity": _f(g2)},
            "spike_days": int(len(spikes)), "spike_fwd20_mean": _f(fwd.reindex(spikes.index).mean()),
            "all_fwd20_mean": _f(fwd.reindex(df.index).mean()),
            "note": "Daily comment counts for the whole subreddit; ticker mentions are not observable from this environment. "
                    "Spike days cluster in a few episodes (2021 above all), so forward returns after spikes are anecdotal, not a test."}


def _f(x):
    return E._f(x)


def run() -> None:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    spy, iwm = R.Series.load(config.BENCHMARK), R.Series.load(config.SIZE_BENCHMARK)
    data_end = spy.dates[-1]
    ev = pd.concat([attention_events().assign(source="wiki"), reddit_events(), news_events()], ignore_index=True)
    missing = [s for s in ev.yahoo_symbol.unique() if not prices.path(s).exists()]
    if missing:
        prices.build_universe_prices(workers=6, symbols=missing)
    ev = E.returns_for(ev, spy, iwm, data_end)
    ev.to_parquet(EVENTS_PATH, index=False)
    se = build_signals(ev).reset_index(drop=True)
    study = E.event_study(se, REGISTRY)
    paths, placebo, port = E.pass_two(se, se[["yahoo_symbol", "filing_date"]], spy)
    ff = factors.load()
    pstats, curves = E.portfolios(port, spy, iwm, ff)
    se.to_parquet(SIGNAL_EVENTS_PATH, index=False)
    # Attention-ratio sensitivity (pre-registered threshold 3x).
    grid = []
    sp = ev[(ev.kind == "spike") & (ev.source == "wiki") & ev.investable & (ev.filing_date >= "2016-01-01")]
    for k in (3, 5, 10, 20):
        d = sp[sp.ratio >= k].sort_values("filing_date")
        d = d[apply_cooldown(d.filing_date, d.issuer_cik)]
        for sample in ("in_sample", "out_of_sample"):
            x = d[d["sample"] == sample]
            cm = clustered_mean(x[f"exc_{E.PH}"].values, x["month"].values)
            grid.append({"param": "spike_min_ratio", "value": k, "sample": sample, "n": cm["n"], "mean": E._f(cm["mean"]), "t": E._f(cm["t"])})
    wm = wikipedia.ticker_articles()
    summary = {
        "generated": pd.Timestamp.now().isoformat(timespec="seconds"),
        "config": {"horizons": E.H, "primary_horizon": E.PH, "event_start": "2016-01-01", "in_sample_end": config.IN_SAMPLE_END,
                   "min_price": config.MIN_PRICE, "min_median_dollar_volume": config.MIN_MEDIAN_DOLLAR_VOLUME,
                   "portfolio_hold_days": E.PORT_HOLD, "cost_tiers_bps": config.COST_TIERS, "placebo_draws": E.PLACEBO_K,
                   "cooldown_days": config.SIGNAL_COOLDOWN_DAYS, "price_data_end": str(data_end),
                   "factor_data_end": str(ff.index.max().date()), "spike_ratio": SPIKE_RATIO, "spike_min_views": SPIKE_MIN_VIEWS,
                   "baseline_days": BASE_DAYS},
        "signals": [{"key": s.key, "name": s.name, "direction": s.direction, "definition": s.definition, "rationale": s.rationale}
                    for s in SIGNALS],
        "event_study": study, "placebo": E.placebo_test(se, placebo, REGISTRY), "portfolios": pstats,
        "robustness_grid": grid, "robust_all_priced": {},
        "coverage": {"wikidata_mappings": int(len(wm)),
                     "tickers_downloaded": int(sum((config.RAW / "wiki" / f"{t}.parquet").exists() for t in wm.ticker)),
                     "tickers_with_events": int(ev.ticker.nunique()),
                     "note": "Pageviews are fetched from a throttled API; coverage below 100% is the unfetched tail of an "
                             "arbitrary Wikidata ordering (equal by exchange). Companies below the view thresholds never trigger.",
                     "spike_days": int((ev.kind == "spike").sum()), "rising_days": int((ev.kind == "rising").sum()),
                     "investable_share": float(ev.investable.mean())},
        "known_answers": known_answers(),
        "wsb": wsb_analysis(spy, iwm),
        "reddit": reddit_summary(ev),
        "main_crowd_signal": "bloomberg_news" if (ev.source == "news").any() else "wikipedia",
        "sources_status": {"wikipedia": "live: daily page views, 2015 onward (history used in the study)",
                           "reddit": "live: per-ticker daily post mentions and model sentiment from r/wallstreetbets, r/stocks "
                                     "(r/investing left out: its download did not finish; Arctic Shift archive of Reddit posts; comments not used). Replaces "
                                     "the subreddit-wide WallStreetBets activity index, which is kept only as market context.",
                           "bloomberg_news": "live: Bloomberg daily story counts and sentiment (main crowd signal)"
                                             if (ev.source == "news").any() else
                                             "not loaded: no refreshed Bloomberg news workbooks; Wikipedia is the crowd signal",
                           "stocktwits": "live: recent messages with self-tagged Bullish/Bearish sentiment (Radar only, no history)",
                           "news_headlines": "live: latest Google News headlines per company (Radar only, no history)",
                           "news_gdelt": "blocked: the connection to GDELT drops at the network egress (0 of 6 attempts)",
                           "google_trends": "blocked: rate-limited (429), no official API"},
    }
    (OUT / "summary.json").write_text(json.dumps(summary, default=str))
    (OUT / "paths.json").write_text(json.dumps(E.mean_paths(se, paths)))
    (OUT / "curves.json").write_text(json.dumps(curves))
    log.info("crowd study complete in %.0fs: %d signal events", time.time() - t0, len(se))
