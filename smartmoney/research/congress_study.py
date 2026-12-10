"""Congress study: do House members' disclosed stock trades predict returns?

Events are keyed on the PTR *filing date* (the day the trade became public); entry is the close of the next
trading day, exactly as in the insider study, and the same machinery (month-clustered t, same-stock placebo,
Holm, calendar-time portfolios with costs on FF5 + momentum, in-sample <= 2018 / out-of-sample 2019+) is reused.

Amounts are disclosed as bands. Every test is run unweighted (one event = one vote) and, separately, weighted by
the band midpoint, so a few large trades cannot hide behind many small ones or vice versa.
"""
from __future__ import annotations

import json
import logging
import time

import numpy as np
import pandas as pd
from scipy.stats import norm

from .. import config
from ..insiders.signals import Signal, apply_cooldown
from ..sources import congress, factors, prices
from . import insider_study as E
from . import returns as R
from .stats import clustered_mean, holm

log = logging.getLogger(__name__)
OUT = config.RESULTS / "congress"
EVENTS_PATH = config.PROCESSED / "congress_events.parquet"
SIGNAL_EVENTS_PATH = config.PROCESSED / "congress_signal_events.parquet"
CLUSTER_DAYS, INSIDER_DAYS = 30, 90
_T = lambda e: pd.Series(True, index=e.index)  # noqa: E731

SIGNALS: list[Signal] = [
    Signal("CONG_BUY", "Any member purchase", 1, "buy", "congress",
           "A House member (or spouse, joint or dependent account) discloses an open-market purchase of a listed "
           "common stock. One event per company per 30 days.",
           "Members may trade on policy information (Ziobrowski et al. 2011); later work finds little edge "
           "(Eggers & Hainmueller 2013).", _T),
    Signal("CONG_BUY_CLUSTER", "Cluster purchase (2+ members)", 1, "buy", "congress",
           f"Two or more different members disclose purchases of the same company within {CLUSTER_DAYS} days; "
           "dated on the filing that completes the cluster.",
           "Independent buyers agreeing is stronger evidence than one buyer (as with insider clusters).", _T),
    Signal("CONG_BUY_LEADER", "Leadership purchase", 1, "buy", "congress",
           "Purchase disclosed by (or for the household of) the Speaker, a floor leader or a whip, in office on the "
           "trade date.",
           "Leaders set the agenda and see legislation earliest.", _T),
    Signal("CONG_BUY_COMMITTEE", "Committee-relevant purchase", 1, "buy", "congress",
           "Purchase of a company whose industry (SIC) falls under a committee the member sat on at the trade "
           "date (pre-specified map, e.g. Financial Services -> SIC 6000-6799). Only trades with a known roster.",
           "Committee members get the most specific information about the industries they oversee.", _T),
    Signal("CONG_BUY_LARGE", "Large purchase (>= $50,001)", 1, "buy", "congress",
           "Purchase whose largest single disclosed band starts at $50,001 or more.",
           "A bigger bet signals more conviction.", _T),
    Signal("CONG_SELL", "Member sale", -1, "sell", "congress",
           "Full or partial sale of a listed common stock. One event per company per 30 days.",
           "If members trade on information, their sales should precede underperformance.", _T),
    Signal("CONG_BUY_PLUS_INSIDER", "Member buy + insider buy", 1, "buy", "congress",
           f"A member purchase filed within {INSIDER_DAYS} days after a corporate insider's open-market purchase "
           "of the same company was public (Form 4 filed on or before the PTR filing date).",
           "Two informed groups agreeing should be stronger than either alone.", _T),
]
REGISTRY = {s.key: s for s in SIGNALS}


# ------------------------------------------------------------------ events
def trade_events(d: pd.DataFrame) -> pd.DataFrame:
    """One event per (member, filing, company, side) from the included trade rows."""
    d = d[d.include & d.side.isin(["buy", "sell"])].copy()
    d["member"] = d.bioguide.fillna(d["last"] + "-" + d.state_dst)
    g = d.groupby(["member", "doc_id", "issuer_cik", "side"], as_index=False).agg(
        filing_date=("filing_date", "first"), trade_date=("trade_date", "min"), last_trade=("trade_date", "max"),
        yahoo_symbol=("yahoo_symbol", "first"), ticker=("ticker", "first"), name=("last", "first"),
        state_dst=("state_dst", "first"), n_tx=("asset", "size"), amount_mid=("amount_mid", "sum"),
        max_band_lo=("amount_lo", "max"), owners=("owner_kind", lambda x: ",".join(sorted(set(x)))),
        spouse_only=("spouse", "all"), leadership=("leadership_title", "first"),
        committee_relevant=("committee_relevant", "any"), committee_known=("committee_known", "any"),
        relevant_committee=("relevant_committee", "first"), lag_days=("lag_days", "max"))
    g["issuer_cik"] = g.issuer_cik.astype("int64")
    return g


def build_signals(ev: pd.DataFrame, ins_buys: pd.DataFrame) -> pd.DataFrame:
    e = ev[ev.investable & (ev.filing_date >= pd.Timestamp(config.EVENT_START))].sort_values("filing_date")
    b, s = e[e.side == "buy"], e[e.side == "sell"]
    # cluster: >= 2 distinct members' purchase filings within CLUSTER_DAYS
    cl = []
    for cik, g in b.groupby("issuer_cik"):
        dates, mem = g.filing_date.values, g.member.values
        for i in range(len(g)):
            w = (dates >= dates[i] - np.timedelta64(CLUSTER_DAYS, "D")) & (dates <= dates[i])
            if len(set(mem[w])) >= 2:
                cl.append(g.index[i])
    # member buy + earlier public insider purchase
    ib = ins_buys.groupby("issuer_cik").filing_date.apply(lambda x: np.sort(x.values.astype("datetime64[D]")))
    def has_ins(r):
        x = ib.get(r.issuer_cik)
        if x is None:
            return False
        fd = np.datetime64(r.filing_date, "D")
        i = np.searchsorted(x, fd, side="right")
        return i > 0 and (fd - x[i - 1]) <= np.timedelta64(INSIDER_DAYS, "D")
    b = b.assign(insider_before=[has_ins(r) for r in b.itertuples()])
    parts = {"CONG_BUY": b, "CONG_BUY_CLUSTER": b.loc[cl], "CONG_BUY_LEADER": b[b.leadership.notna()],
             "CONG_BUY_COMMITTEE": b[b.committee_relevant], "CONG_BUY_LARGE": b[b.max_band_lo >= congress.LARGE_MIN],
             "CONG_SELL": s, "CONG_BUY_PLUS_INSIDER": b[b.insider_before]}
    out = []
    for k, d in parts.items():
        d = d.sort_values("filing_date")
        d = d[apply_cooldown(d.filing_date, d.issuer_cik)]
        out.append(d.assign(signal=k))
    se = pd.concat(out, ignore_index=True)
    se["direction"] = se.signal.map(lambda k: REGISTRY[k].direction)
    se["event_id"] = se.signal + "-" + se.yahoo_symbol + "-" + se.filing_date.dt.strftime("%Y%m%d")
    se["weight"] = se.amount_mid.clip(lower=1.0)
    se["insider_before"] = se["insider_before"].fillna(False).astype(bool)
    return se


# ------------------------------------------------------------------ midpoint-weighted statistics
def wmean_cluster(x, w, cl) -> dict:
    x, w, cl = np.asarray(x, float), np.asarray(w, float), np.asarray(cl)
    ok = np.isfinite(x) & np.isfinite(w) & (w > 0)
    x, w, cl = x[ok], w[ok], cl[ok]
    if len(x) < 2:
        return {"n": int(len(x)), "mean": None, "se": None, "t": None}
    m = (w * x).sum() / w.sum()
    u = pd.Series(w * (x - m)).groupby(cl).sum().values
    G = len(u)
    se = np.sqrt((u ** 2).sum() * G / max(G - 1, 1)) / w.sum() if G > 1 else np.nan
    top = np.sort(w)[::-1]
    return {"n": int(len(x)), "mean": E._f(m), "se": E._f(se), "t": E._f(m / se) if se and se > 0 else None,
            "top5_weight_share": E._f(top[:5].sum() / w.sum())}


def weighted_tables(se: pd.DataFrame, placebo: np.ndarray) -> dict:
    out = {}
    se = se.reset_index(drop=True)
    for key, idx in se.groupby("signal").indices.items():
        g = se.iloc[idx]
        res = {sample: {str(h): wmean_cluster(gg[f"exc_{h}"], gg["weight"], gg["month"]) for h in E.H}
               for sample, gg in (("full", g), ("in_sample", g[g["sample"] == "in_sample"]),
                                  ("out_of_sample", g[g["sample"] == "out_of_sample"]))}
        real, pl, w = g[f"exc_{E.PH}"].values, placebo[idx], g["weight"].values
        ok = np.isfinite(real) & np.isfinite(pl).all(1)
        if ok.sum() >= 20:
            rm = (w[ok] * real[ok]).sum() / w[ok].sum()
            pm = (w[ok, None] * pl[ok]).sum(0) / w[ok].sum()
            d = REGISTRY[key].direction
            p = (1 + (d * (pm - rm) >= 0).sum()) / (len(pm) + 1) if d else \
                (1 + (np.abs(pm - pm.mean()) >= abs(rm - pm.mean())).sum()) / (len(pm) + 1)
            res["placebo"] = {"real_mean": E._f(rm), "placebo_mean": E._f(pm.mean()), "difference": E._f(rm - pm.mean()),
                              "p_empirical": E._f(p)}
        out[key] = res
    return out


# ------------------------------------------------------------------ descriptive
def describe(d: pd.DataFrame, ev: pd.DataFrame, se: pd.DataFrame) -> dict:
    f = pd.read_parquet(congress.FILINGS_PATH)
    inc = d[d.include]
    lag = inc.lag_days.dropna()
    by_year = f.groupby("year").agg(ptrs=("doc_id", "size"), electronic=("electronic", "sum")).reset_index()
    tby = inc.assign(year=inc.filing_date.dt.year).groupby("year").size()
    by_year["included_trades"] = by_year.year.map(tby).fillna(0).astype(int)
    b = ev[ev.side == "buy"]
    cnt = b.groupby("name").size().sort_values(ascending=False)
    top = [{"member": m, "buy_events": int(n), "share": E._f(n / len(b))} for m, n in cnt.head(10).items()]
    wts = b.groupby("name").amount_mid.sum().sort_values(ascending=False)
    shares = cnt / cnt.sum()
    return {
        "filings": {"ptrs": int(len(f)), "electronic": int(f.electronic.sum()), "scanned_skipped": int((~f.electronic).sum()),
                    "fetched": int(f.fetched.fillna(False).sum()),
                    "no_transactions_parsed": int((f.electronic & (f.n_tx.fillna(0) == 0)).sum()),
                    "member_matched": E._f(f.bioguide.notna().mean()), "by_year": by_year.to_dict("records")},
        "rows": {"parsed": int(len(d)), "included": int(len(inc)),
                 "exclusions": {k: int(v) for k, v in d.loc[~d.include, "exclude_reason"].value_counts().items()},
                 "owner": {k: int(v) for k, v in inc.owner_kind.value_counts().items()},
                 "side": {k: int(v) for k, v in inc.side.value_counts().items()},
                 "ticker_reused_repriced": int((inc.ticker_reused).sum())},
        "lag": {"median": E._f(lag.median()), "mean": E._f(lag.mean()), "p75": E._f(lag.quantile(0.75)),
                "p90": E._f(lag.quantile(0.9)), "share_over_45d": E._f((lag > 45).mean()),
                "hist": [{"lo": int(a), "hi": int(a + 15), "n": int(((lag >= a) & (lag < a + 15)).sum())}
                         for a in range(0, 180, 15)] + [{"lo": 180, "hi": None, "n": int((lag >= 180).sum())}]},
        "concentration": {"members_with_buys": int(cnt.size), "top_traders": top,
                          "top5_share_of_buy_events": E._f(cnt.head(5).sum() / max(len(b), 1)),
                          "top5_share_of_buy_dollars": E._f(wts.head(5).sum() / max(wts.sum(), 1)),
                          "herfindahl_events": E._f((shares ** 2).sum()),
                          "effective_members": E._f(1 / (shares ** 2).sum()) if len(shares) else None},
        "committee": {"known_share_of_buys": E._f(b.committee_known.mean()) if len(b) else None,
                      "gap": list(congress.COMMITTEE_GAP),
                      "note": "House committee rosters are available for the 112th-115th Congresses (Stewart, MIT) and "
                              "the current 119th (Clerk). 2019-2024 trades have no free roster here, so the committee "
                              "test uses only trades outside that gap.",
                      "map": {k: [list(x) for x in v] for k, v in congress.COMMITTEE_SIC.items()}},
        "investable_share": E._f(ev.investable.mean()),
    }


def combo_test(se: pd.DataFrame) -> dict:
    """Is a member buy that follows a public insider buy stronger than a member buy alone?"""
    b = se[se.signal == "CONG_BUY"]
    out = {}
    for h in (20, E.PH, 90):
        a, c = b[b.insider_before], b[~b.insider_before]
        ma, mc = clustered_mean(a[f"exc_{h}"].values, a["month"].values), clustered_mean(c[f"exc_{h}"].values, c["month"].values)
        diff = np.where(b.insider_before, 1.0, 0.0)
        # difference of means with month-clustered SE via regression on an indicator
        y = b[f"exc_{h}"].values
        ok = np.isfinite(y)
        res = {"with_insider": {"n": ma["n"], "mean": E._f(ma["mean"]), "t": E._f(ma["t"])},
               "without": {"n": mc["n"], "mean": E._f(mc["mean"]), "t": E._f(mc["t"])}}
        if ok.sum() > 10 and diff[ok].sum() >= 5:
            import statsmodels.api as sm
            X = sm.add_constant(diff[ok])
            r = sm.OLS(y[ok], X).fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(b["month"].values[ok])[0]})
            res["difference"] = {"mean": E._f(r.params[1]), "t": E._f(r.tvalues[1]), "p": E._f(r.pvalues[1])}
        out[str(h)] = res
    return out


def known_answers(d: pd.DataFrame) -> dict:
    """Facts that must hold if parsing and member matching are right."""
    p = d[(d["last"].str.contains("Pelosi", na=False))]
    sp = p[p.owner == "SP"]
    lead = sp[sp.trade_date.between("2019-01-03", "2023-01-03")]
    return {"pelosi_rows": int(len(p)), "pelosi_spouse_share": E._f(len(sp) / max(len(p), 1)),
            "pelosi_speaker_flag_share_2019_2022": E._f(lead.leadership_title.eq("Speaker of the House").mean()) if len(lead) else None,
            "note": "Nancy Pelosi's disclosed trades are made by her husband (owner SP); while she was Speaker "
                    "(2019-01-03 to 2023-01-03) every one should carry the leadership flag."}


# ------------------------------------------------------------------ run
def run() -> None:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    spy, iwm = R.Series.load(config.BENCHMARK), R.Series.load(config.SIZE_BENCHMARK)
    data_end = spy.dates[-1]
    d = congress.load()
    ev = trade_events(d)
    missing = [s for s in ev.yahoo_symbol.dropna().unique() if not prices.path(s).exists()]
    if missing:
        log.info("downloading prices for %d congress symbols", len(missing))
        prices.build_universe_prices(workers=6, symbols=missing)
    ev = E.returns_for(ev, spy, iwm, data_end)
    ev.to_parquet(EVENTS_PATH, index=False)
    ins = pd.read_parquet(config.PROCESSED / "insider_events.parquet", columns=["issuer_cik", "filing_date", "side", "group"])
    ins_buys = ins[(ins.side == "buy") & (ins.group == "insider")]
    se = build_signals(ev, ins_buys).reset_index(drop=True)
    study = E.event_study(se, REGISTRY)
    paths, placebo, port = E.pass_two(se, se[["yahoo_symbol", "filing_date"]], spy)
    ff = factors.load()
    pstats, curves = E.portfolios(port.assign(wt=1.0), spy, iwm, ff)
    wstats, _ = E.portfolios(port, spy, iwm, ff)  # midpoint-weighted books
    se.to_parquet(SIGNAL_EVENTS_PATH, index=False)
    grid = []
    b = ev[(ev.side == "buy") & ev.investable & (ev.filing_date >= pd.Timestamp(config.EVENT_START))]
    for lo in (15_001, 50_001, 100_001, 250_001):
        x = b[b.max_band_lo >= lo].sort_values("filing_date")
        x = x[apply_cooldown(x.filing_date, x.issuer_cik)]
        for sample in ("in_sample", "out_of_sample"):
            y = x[x["sample"] == sample]
            cm = clustered_mean(y[f"exc_{E.PH}"].values, y["month"].values)
            grid.append({"param": "large_min_band", "value": lo, "sample": sample, "n": cm["n"],
                         "mean": E._f(cm["mean"]), "t": E._f(cm["t"])})
    for who in ("member", "spouse"):
        x = b[b.owners == who].sort_values("filing_date")
        x = x[apply_cooldown(x.filing_date, x.issuer_cik)]
        for sample in ("in_sample", "out_of_sample"):
            y = x[x["sample"] == sample]
            cm = clustered_mean(y[f"exc_{E.PH}"].values, y["month"].values)
            grid.append({"param": "owner_only", "value": who, "sample": sample, "n": cm["n"], "mean": E._f(cm["mean"]),
                         "t": E._f(cm["t"])})
    weighted = weighted_tables(se, placebo)
    pw = {k: v["full"][str(E.PH)].get("t") for k, v in weighted.items()}
    for k, t in pw.items():  # one-sided direction-aware p for Holm on the weighted primary test
        dirn = REGISTRY[k].direction
        weighted[k]["p_primary"] = None if t is None else E._f(float(norm.sf(dirn * t)))
    wh = holm({k: v.get("p_primary") for k, v in weighted.items()})
    for k in weighted:
        weighted[k]["p_holm_primary"] = E._f(wh.get(k))
        weighted[k]["portfolio"] = {s: (wstats.get(k, {}).get(s) or {}).get("ff6_gross") for s in ("full", "in_sample", "out_of_sample")}
    summary = {
        "generated": pd.Timestamp.now().isoformat(timespec="seconds"),
        "config": {"horizons": E.H, "primary_horizon": E.PH, "in_sample_end": config.IN_SAMPLE_END,
                   "min_price": config.MIN_PRICE, "min_median_dollar_volume": config.MIN_MEDIAN_DOLLAR_VOLUME,
                   "portfolio_hold_days": E.PORT_HOLD, "cost_tiers_bps": config.COST_TIERS, "placebo_draws": E.PLACEBO_K,
                   "cooldown_days": config.SIGNAL_COOLDOWN_DAYS, "price_data_end": str(data_end),
                   "factor_data_end": str(ff.index.max().date()), "cluster_days": CLUSTER_DAYS,
                   "insider_window_days": INSIDER_DAYS, "large_min_band": congress.LARGE_MIN,
                   "event_date": "PTR filing date (public); entry at the next trading day's close",
                   "weighting": "event study unweighted; separate tables weight each event by its disclosed band midpoint"},
        "signals": [{"key": s.key, "name": s.name, "direction": s.direction, "definition": s.definition,
                     "rationale": s.rationale} for s in SIGNALS],
        "event_study": study, "placebo": E.placebo_test(se, placebo, REGISTRY), "portfolios": pstats,
        "weighted": weighted, "robustness_grid": grid, "combo_insider": combo_test(se),
        "data": describe(d, ev, se), "known_answers": known_answers(d),
        "sources_status": {"house": "live: Clerk PTR index + electronically filed PTR PDFs (text-parsed)",
                           "house_scanned": "skipped: paper filings are scanned images (count reported)",
                           "senate": congress.SENATE_STATUS,
                           "committees": "Stewart (MIT) rosters to Jan 2019 + Clerk current roster; 2019-2024 not available"},
    }
    (OUT / "summary.json").write_text(json.dumps(summary, default=str))
    (OUT / "paths.json").write_text(json.dumps(E.mean_paths(se, paths)))
    (OUT / "curves.json").write_text(json.dumps(curves))
    log.info("congress study complete in %.0fs: %d signal events", time.time() - t0, len(se))
