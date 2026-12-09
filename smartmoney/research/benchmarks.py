"""Characteristic-matched benchmarks (Daniel, Grinblatt, Titman & Wermers 1997 style).

A stock's return is compared with stocks that LOOK like it, not with the S&P 500.
At every month-end f:
    universe  = stocks priced >= $3 with median 20-day dollar volume >= $0.5M
                (the same investability screen the signals use)
    size      = raw close x shares outstanding (latest SEC filing filed BEFORE f,
                split-adjusted to f, at most 18 months old)
    value     = book equity (latest filing before f, <= 18 months old) / size
    momentum  = return from f-252 to f-21 trading days (12-1 month)
Stocks are sorted sequentially: size quintiles, then value quintiles within size,
then momentum quintiles within those (125 groups). A second, 25-group size x
momentum sort covers stocks without book equity. Each group is EQUAL-weighted
(events are averaged equally, so an equal-weighted peer group is the like-for-like
bar; a value-weighted one would make the average stock look bad) and held
buy-and-hold until the next month-end.

An event is benchmarked against the group its stock belonged to at the last
month-end on or before its signal day (point-in-time: no look-ahead), over
exactly the stock's own entry and exit dates.

Limits: the universe is the stocks this project has prices for (Yahoo's free
history), so it inherits the dead-company gap measured by the survivorship
bounds; breakpoints use all universe stocks, not NYSE-only; a multi-class company
priced on one class is sized with total shares.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import config
from ..sources import fundamentals, prices
from . import returns as R
from .universe import symbol_ciks

log = logging.getLogger(__name__)
OUT_IDX = config.PROCESSED / "char_bench_index.parquet"
OUT_ASSIGN = config.PROCESSED / "char_bench_assign.parquet"
MAX_AGE = pd.Timedelta(days=548)
START = pd.Timestamp("2010-12-01")


def _panel(syms: list[str]) -> tuple[pd.DatetimeIndex, dict[str, np.ndarray]]:
    cal = pd.DatetimeIndex(R.Series.load(config.BENCHMARK).dates)
    cal = cal[cal >= START]
    adj, raw, close, dvol = {}, {}, {}, {}
    for s in syms:
        df = pd.read_parquet(prices.path(s), columns=["date", "close", "adjclose", "raw_close", "volume"])
        df = df[df.date >= START].drop_duplicates("date").set_index("date")
        if len(df) < 30:
            continue
        df = df.reindex(cal)
        adj[s], raw[s], close[s] = df.adjclose.values, df.raw_close.values, df.close.values
        dvol[s] = (df.close * df.volume).values
    cols = list(adj)
    M = {k: np.column_stack([d[c] for c in cols]).astype("float64") for k, d in
         (("adj", adj), ("raw", raw), ("close", close), ("dvol", dvol))}
    M["cols"] = np.array(cols)
    return cal, M


def _asof(fund: pd.DataFrame, item: str, grid: pd.DataFrame) -> pd.Series:
    f = fund[fund.item == item][["cik", "filed", "end", "val"]].copy()
    f["avail"] = (f.filed + pd.Timedelta(days=1)).astype("datetime64[ns]")   # usable the day AFTER filing
    f["end"] = f["end"].astype("datetime64[ns]")
    f = f.sort_values("avail")
    g = grid.assign(f=grid.f.astype("datetime64[ns]")).sort_values("f")
    m = pd.merge_asof(g, f, left_on="f", right_on="avail", by="cik", direction="backward")
    m.loc[(m.f - m.end) > MAX_AGE, "val"] = np.nan                 # stale numbers are not used
    return m.set_index(["cik", "f"])[["val", "filed"]]


def _qsort(x: pd.Series, groups: pd.Series | None, q: int = 5) -> pd.Series:
    """Quintile ranks (0..q-1) of x within each group."""
    def one(v):
        r = v.rank(method="first")
        return np.ceil(r / len(v) * q).clip(1, q) - 1 if len(v) >= q else pd.Series(np.nan, index=v.index)
    if groups is None:
        return one(x)
    return x.groupby(groups, group_keys=False).apply(one)


def build() -> None:
    uni = symbol_ciks()
    cal, M = _panel(uni.yahoo_symbol.tolist())
    cols = M["cols"]
    cik_of = uni.set_index("yahoo_symbol").cik.reindex(cols).values
    fund = fundamentals.load()
    month = cal.to_period("M")
    f_idx = np.where(month[:-1] != month[1:])[0]                   # last trading day of each month
    f_idx = f_idx[f_idx >= 252]
    log.info("benchmark panel: %d days x %d stocks, %d formations", len(cal), len(cols), len(f_idx))

    grid = pd.DataFrame([(c, cal[i]) for i in f_idx for c in np.unique(cik_of)], columns=["cik", "f"])
    sh, be = _asof(fund, "shares", grid), _asof(fund, "book", grid)
    k_split = M["raw"] / M["close"]                                # raw / split-adjusted close
    dv_med = pd.DataFrame(M["dvol"]).rolling(20, min_periods=10).median().values

    assign, idx_cols = [], {}
    n_days = len(cal)
    levels = {}
    for a, i in enumerate(f_idx):
        j_end = f_idx[a + 1] if a + 1 < len(f_idx) else n_days - 1
        f = cal[i]
        d = pd.DataFrame({"sym": cols, "cik": cik_of, "raw": M["raw"][i], "dv": dv_med[i],
                          "mom": M["adj"][i - 21] / M["adj"][i - 252] - 1})
        key = pd.MultiIndex.from_arrays([d.cik, pd.DatetimeIndex(np.repeat(f, len(d))).astype("datetime64[ns]")])
        s_ = sh.reindex(key)
        d["shares"], d["sh_filed"] = s_.val.values, s_.filed.values
        d["book"] = be.reindex(key).val.values
        # split-adjust shares from their filing date to f
        fi = np.clip(cal.searchsorted(pd.to_datetime(d.sh_filed)), 0, i)
        col = np.arange(len(cols))
        ratio = k_split[fi, col] / k_split[i, col]
        d["me"] = d.raw * d.shares * np.where(np.isfinite(ratio) & (ratio > 0), ratio, 1.0)
        d["bm"] = d.book / d.me
        d = d[(d.raw >= config.MIN_PRICE) & (d.dv >= config.MIN_MEDIAN_DOLLAR_VOLUME)
              & np.isfinite(d.me) & (d.me > 0) & np.isfinite(d.mom)].copy()
        if len(d) < 250:
            continue
        d["sz"] = _qsort(d.me, None)
        d["mo2"] = _qsort(d.mom, d.sz)
        d["p2"] = (25 * 5 + d.sz * 5 + d.mo2).astype(int)          # ids 125..149
        h = d[np.isfinite(d.bm)].copy()
        h["bm_q"] = _qsort(h.bm.where(h.book > 0, -1.0), h.sz)    # negative book -> lowest value group
        h["mo3"] = _qsort(h.mom, [h.sz, h.bm_q])
        d["p3"] = (h.sz * 25 + h.bm_q * 5 + h.mo3).reindex(d.index)
        assign.append(d[["sym", "p3", "p2", "me", "bm", "mom"]].assign(f=f))
        # buy-and-hold equal-weighted group returns over (i, j_end]
        ci = pd.Index(cols).get_indexer(d.sym)
        grow = M["adj"][i:j_end + 1, ci] / M["adj"][i, ci]
        grow = pd.DataFrame(grow).ffill().values                     # a stock that stops trading is held at its last price
        for pcol in ("p3", "p2"):
            g = d[pcol].values
            for pid in np.unique(g[np.isfinite(g)]).astype(int):
                m = g == pid
                w = np.full(m.sum(), 1.0 / m.sum())
                v = grow[:, m] @ w
                r = v[1:] / v[:-1] - 1
                levels.setdefault(pid, {}).update(dict(zip(range(i + 1, j_end + 1), r)))
    rets = pd.DataFrame({pid: pd.Series(v) for pid, v in levels.items()}).reindex(range(n_days))
    idx = (1 + rets.fillna(0.0)).cumprod()
    idx[rets.isna().cumprod().astype(bool)] = np.nan                 # before a group first exists
    idx.index = cal
    idx.columns = idx.columns.astype(str)
    idx.to_parquet(OUT_IDX)
    a = pd.concat(assign, ignore_index=True)
    a.to_parquet(OUT_ASSIGN, index=False)
    log.info("benchmarks: %d groups, %d stock-months, %.0f%% with book equity",
             idx.shape[1], len(a), 100 * a.p3.notna().mean())


def char_returns(ev: pd.DataFrame, horizons=(5, 20, 60, 90, 180)) -> pd.DataFrame:
    """Characteristic-adjusted forward returns for events with yahoo_symbol, sig_date, entry_date, ret_h."""
    idx = pd.read_parquet(OUT_IDX)
    a = pd.read_parquet(OUT_ASSIGN, columns=["sym", "f", "p3", "p2"])
    cal = idx.index.values.astype("datetime64[D]")
    lev = idx.values
    col_of = {int(c): k for k, c in enumerate(idx.columns.astype(int))}
    ev = ev.copy()
    a = a.assign(f=a.f.astype("datetime64[ns]")).sort_values("f")
    e = ev[["yahoo_symbol", "sig_date"]].reset_index()
    e["sig_date"] = pd.to_datetime(e.sig_date).astype("datetime64[ns]")
    e = e.sort_values("sig_date")
    e = pd.merge_asof(e.dropna(subset=["sig_date"]), a, left_on="sig_date", right_on="f", left_by="yahoo_symbol",
                      right_by="sym", direction="backward").set_index("index")
    stale = (e.sig_date - e.f) > pd.Timedelta(days=40)
    grp = e.p3.where(e.p3.notna(), e.p2).where(~stale)
    ev["bench_group"] = grp.reindex(ev.index)
    ev["bench_kind"] = pd.Series(np.where(e.p3.notna() & ~stale, "svm", np.where(e.p2.notna() & ~stale, "sm", "")),
                                        index=e.index).reindex(ev.index).fillna("")
    data_end = cal[-1]
    for h in horizons:
        ev[f"bench_{h}"] = np.nan
    for sym, ix in ev.groupby("yahoo_symbol").indices.items():
        sub = ev.iloc[ix]
        s = R.Series.load(sym)
        if s is None:
            continue
        e0 = np.searchsorted(s.dates, sub.entry_date.values.astype("datetime64[D]"))
        ended = s.dates[-1] < data_end - np.timedelta64(10, "D")
        g = sub.bench_group.values
        for h in horizons:
            j = e0 + h
            exit_d = np.where(j < len(s.dates), s.dates[np.minimum(j, len(s.dates) - 1)],
                              s.dates[-1] if ended else np.datetime64("NaT"))
            ok = np.isfinite(g) & ~np.isnat(exit_d) & ~np.isnat(sub.entry_date.values.astype("datetime64[D]"))
            out = np.full(len(sub), np.nan)
            if ok.any():
                c = np.array([col_of.get(int(x), -1) for x in g[ok]])
                i0 = np.searchsorted(cal, sub.entry_date.values.astype("datetime64[D]")[ok], side="right") - 1
                i1 = np.searchsorted(cal, exit_d[ok].astype("datetime64[D]"), side="right") - 1
                v = np.full(ok.sum(), np.nan)
                good = (c >= 0) & (i0 >= 0) & (i1 >= 0)
                v[good] = lev[i1[good], c[good]] / lev[i0[good], c[good]] - 1
                out[ok] = v
            ev.iloc[ix, ev.columns.get_loc(f"bench_{h}")] = out
    for h in horizons:
        ev[f"char_{h}"] = ev[f"ret_{h}"] - ev[f"bench_{h}"]
    return ev
