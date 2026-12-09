"""The fair test: every signal on the site re-scored the way a professional would.

1. Peer-group benchmark. Each event's return is measured against stocks of the
   same size, value and momentum (benchmarks.py), not the S&P 500. Results are
   shown next to the S&P-500 comparison on the SAME events, so the change is
   attributable to the benchmark, not to a different sample.
2. One correction for testing many ideas. Every directional signal on the site
   (insiders, institutions, crowd, combined) is one family. Benjamini-Hochberg
   (false-discovery rate 5%) and Holm (family-wise 5%) are applied to the
   two-sided, month-clustered p-values of the 60-day peer-adjusted return.
3. Real costs. Net of round-trip trading costs (liquidity tiers), and for
   bearish signals, which can only be acted on by short selling, the stock
   borrow fee for the holding period as well.
4. Verdict. "Robust edge" needs all of: the hypothesised direction, surviving
   the false-discovery correction, the same sign out of sample (2019+), and a
   positive average after costs.
5. Benchmark check. Random stock-months from the same universe should average
   about zero against their peers; that average is reported as a bias check.
"""
from __future__ import annotations

import json
import logging

import numpy as np
import pandas as pd

from .. import config
from . import benchmarks as B
from . import returns as R
from .stats import summarize

log = logging.getLogger(__name__)
OUT = config.RESULTS / "fair"
PH = config.PRIMARY_HORIZON
HZ = (5, 20, 60, 90, 180)
SOURCES = (("insiders", "Insiders", "insider_signal_events"), ("institutions", "Institutions", "f13_signal_events"),
           ("crowd", "Crowd", "crowd_signal_events"), ("congress", "Congress", "congress_signal_events"))
COLS = ["signal", "direction", "yahoo_symbol", "issuer_cik", "filing_date", "sig_date", "entry_date", "med_dvol20",
        "month", "sample"] + [f"ret_{h}" for h in HZ] + [f"exc_{h}" for h in HZ]


def _tier(dvol: np.ndarray, tiers) -> np.ndarray:
    out = np.full(len(dvol), tiers[-1][1], float)
    for thr, v in reversed(tiers):
        out[np.nan_to_num(dvol) >= thr] = v
    return out


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, 6) if np.isfinite(x) else None


def bh(p: dict) -> dict:
    keys = [k for k, v in p.items() if v is not None]
    if not keys:
        return {}
    ps = np.array([p[k] for k in keys])
    o = np.argsort(ps)
    q = ps[o] * len(ps) / (np.arange(len(ps)) + 1)
    q = np.minimum.accumulate(q[::-1])[::-1].clip(max=1)
    return {keys[o[i]]: float(q[i]) for i in range(len(keys))}


def holm(p: dict) -> dict:
    keys = [k for k, v in p.items() if v is not None]
    ps = np.array([p[k] for k in keys])
    o = np.argsort(ps)
    adj = np.maximum.accumulate((len(ps) - np.arange(len(ps))) * ps[o]).clip(max=1)
    return {keys[o[i]]: float(adj[i]) for i in range(len(keys))}


def load_events() -> tuple[pd.DataFrame, dict]:
    parts, meta = [], {}
    for mod, label, f in SOURCES:
        if not (config.PROCESSED / f"{f}.parquet").exists():
            continue
        d = pd.read_parquet(config.PROCESSED / f"{f}.parquet", columns=COLS)
        parts.append(d.assign(source=label))
        s = json.loads((config.RESULTS / mod / "summary.json").read_text())
        for k, e in s["event_study"].items():
            meta[k] = {"name": e["meta"]["name"], "source": label, "direction": e["meta"]["direction"]}
    from .synthesis import REGISTRY, combo_signals
    p = pd.read_parquet(config.PROCESSED / "synthesis_panel.parquet")
    c = combo_signals(p)
    parts.append(c[COLS].assign(source="Combined"))
    for k, s in REGISTRY.items():
        meta[k] = {"name": s.name, "source": "Combined", "direction": s.direction}
    ev = pd.concat(parts, ignore_index=True)
    for col in ("filing_date", "sig_date", "entry_date"):
        ev[col] = pd.to_datetime(ev[col])
    return ev, meta


def random_check(n: int = 20000, seed: int = 7) -> dict:
    """Random stock-months: their peer-adjusted 60-day return should average ~0."""
    a = pd.read_parquet(B.OUT_ASSIGN, columns=["sym", "f"])
    end = a.f.max() - pd.Timedelta(days=100)
    a = a[a.f <= end].sample(min(n, len(a)), random_state=seed)
    rows = []
    for sym, g in a.groupby("sym"):
        s = R.Series.load(sym)
        if s is None:
            continue
        i = np.searchsorted(s.dates, g.f.values.astype("datetime64[D]"), side="right") - 1
        e0, e1 = i + 1, i + 1 + PH
        ok = (i >= 0) & (e1 < len(s.dates))
        rows.append(pd.DataFrame({"yahoo_symbol": sym, "sig_date": g.f.values[ok],
                                  "entry_date": pd.to_datetime(s.dates[e0[ok]]),
                                  f"ret_{PH}": s.adj[e1[ok]] / s.adj[e0[ok]] - 1}))
    r = B.char_returns(pd.concat(rows, ignore_index=True), horizons=(PH,))
    x = r[f"char_{PH}"].dropna()
    month = r.loc[x.index, "sig_date"].dt.to_period("M").astype(str).values
    sm = summarize(x.values, month)
    return {"n": int(len(x)), "mean": _f(sm.get("mean")), "t": _f(sm.get("t")), "median": _f(x.median())}


def run() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    ev, meta = load_events()
    log.info("fair test: %d events", len(ev))
    ev = B.char_returns(ev, HZ)
    rt = 2 * _tier(ev.med_dvol20.values, config.COST_TIERS) / 1e4
    borrow = _tier(ev.med_dvol20.values, config.BORROW_TIERS) * PH / 252
    d = ev.direction.values
    ev["net_dir"] = d * ev[f"char_{PH}"] - rt - np.where(d < 0, borrow, 0.0)
    ev["cost"] = rt + np.where(d < 0, borrow, 0.0)

    rows, pvals = [], {}
    for key, g in ev.groupby("signal"):
        m = meta.get(key, {"name": key, "source": g.source.iloc[0], "direction": int(g.direction.iloc[0])})
        c = g[g[f"char_{PH}"].notna()]
        row = {"key": key, **m, "n_events": int(len(g)), "n_matched": int(len(c)),
               "coverage": _f(len(c) / len(g)) if len(g) else None,
               "kind_svm": _f((c.bench_kind == "svm").mean()) if len(c) else None}
        for name, col in (("spy", f"exc_{PH}"), ("peer", f"char_{PH}")):
            sm = summarize(c[col].values, c.month.values)
            row[name] = {"mean": _f(sm.get("mean")), "t": _f(sm.get("t")), "p": _f(sm.get("p")),
                         "median": _f(sm.get("median")), "hit": _f(sm.get("hit_rate")),
                         "ci": [_f(sm.get("ci_lo")), _f(sm.get("ci_hi"))]}
        for smp in ("in_sample", "out_of_sample"):
            cc = c[c["sample"] == smp]
            sm = summarize(cc[f"char_{PH}"].values, cc.month.values)
            row[smp] = {"n": int(sm.get("n", 0)), "mean": _f(sm.get("mean")), "t": _f(sm.get("t"))}
        row["by_horizon"] = {str(h): _f(c[f"char_{h}"].mean()) for h in HZ}
        sm = summarize(c.net_dir.values, c.month.values)
        row["net"] = {"mean": _f(sm.get("mean")), "t": _f(sm.get("t")), "avg_cost": _f(c.cost.mean())}
        rows.append(row)
        if m["direction"] != 0 and len(c) >= 30:
            pvals[key] = row["peer"]["p"]
    q, hp = bh(pvals), holm(pvals)
    for r in rows:
        d, pk = r["direction"], r["peer"]
        r["q_bh"], r["p_holm"] = _f(q.get(r["key"])), _f(hp.get(r["key"]))
        sup = d != 0 and pk["mean"] is not None and np.sign(pk["mean"]) == d
        oos = r["out_of_sample"]["mean"]
        if r["n_matched"] < 30:
            v = "Too few events"
        elif d == 0:
            v = "Control" + (" (behaves as expected)" if (pk["p"] or 0) >= 0.05 else " (unexpected effect)")
        elif r["q_bh"] is None:
            v = "Too few events"
        elif sup and r["q_bh"] < 0.05:
            if oos is None or np.sign(oos) != d:
                v = "Fades out of sample"
            elif (r["net"]["mean"] or 0) <= 0:
                v = "Real, but costs eat it"
            else:
                v = "Robust edge"
        elif sup and (pk["p"] or 1) < 0.05:
            v = "Weak: likely luck"
        elif not sup and (pk["p"] or 1) < 0.05:
            v = "Opposite of the idea"
        else:
            v = "No evidence"
        r["verdict"] = v

    out = {
        "generated": pd.Timestamp.now().isoformat(timespec="seconds"),
        "method": __doc__.strip(), "benchmark_method": B.__doc__.strip(),
        "config": {"horizon": PH, "family_size": len(pvals), "fdr": 0.05, "cost_tiers_bps_one_way": config.COST_TIERS,
                   "borrow_tiers_annual": config.BORROW_TIERS},
        "benchmark": bench_stats(), "random_check": random_check(),
        "signals": sorted(rows, key=lambda r: (r["source"], r["key"])),
    }
    (OUT / "summary.json").write_text(json.dumps(out, default=str))
    log.info("fair test: %s", {r["key"]: r["verdict"] for r in rows})
    return out


def bench_stats() -> dict:
    a = pd.read_parquet(B.OUT_ASSIGN, columns=["f", "p3", "p2"])
    by = a.groupby("f").agg(n=("p2", "size"), svm=("p3", lambda s: s.notna().mean()))
    per = a.groupby(["f", "p3"]).size()
    return {"months": int(len(by)), "first": str(by.index.min().date()), "last": str(by.index.max().date()),
            "stocks_per_month_median": _f(by.n.median()), "stocks_per_month_min": int(by.n.min()),
            "share_with_book_equity": _f(a.p3.notna().mean()), "stocks_per_group_median": _f(per.median())}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
