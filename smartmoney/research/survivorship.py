"""Survivorship bounds for the insider results.

About a third of insider events are in companies with no free price history,
mostly because they later disappeared (bought out or failed). Dropping them can
bias results. We cannot observe their returns, so we bound them:

1. Exit evidence from the filings themselves. For every issuer we take its last
   Form 3/4/5 filing in the SEC data. An issuer that has not filed for a year
   before the data end has exited. A *buyout signature* is a single transaction
   date in its final 30 days of filings on which >= 3 different insiders dispose
   of common stock to zero via code D/U, with >= 75% of that day's dispositions
   ending at zero holdings (a merger closing; forfeitures and bankruptcy
   cancellations rarely look like this). Anything else is an "other exit".
2. Scenarios at the primary 60-trading-day horizon. Unpriced events whose company
   exited within ~90 calendar days are the ones whose window return is most
   likely extreme; they are added back with an assumed excess return:
     - bought out:  all at +30% (typical takeover premium),
     - went bust:   all at -100%,
     - evidence:    buyout signature +30%, other exits -30% (Shumway 1997's
                    average performance-delisting return).
   Unpriced events whose company kept filing through the window are treated as
   missing-at-random (they change nothing in expectation); the tipping point
   below covers the case where they are not.
3. Tipping point: the share of ALL matured unpriced events that would have to
   go bust (for a positive result) or be bought out (for a negative result),
   with the rest matching the observed average, to erase the observed mean.

Unpriced events can only be screened on the filing's own price (>= $3); their
liquidity is unknown. Signals that need price history (BUY_DIP) cannot be
assessed for unpriced events and are marked as such.
"""
from __future__ import annotations

import glob
import json
import logging

import numpy as np
import pandas as pd

from .. import config
from ..insiders import signals as sg
from .stats import summarize

log = logging.getLogger(__name__)
OUT = config.RESULTS / "insiders"
PH = config.PRIMARY_HORIZON
WINDOW_DAYS = 90          # ~60 trading days
INACTIVE_DAYS = 365
BUYOUT, BUST, OTHER_EXIT = 0.30, -1.0, -0.30
NEEDS_PRICE = {"BUY_DIP"}
KNOWN = {"Twitter (taken private 2022)": (1418091, "buyout"), "Activision (Microsoft 2023)": (718877, "buyout"),
         "Celgene (Bristol-Myers 2019)": (816284, "buyout"), "Bed Bath & Beyond (bankrupt 2023)": (886158, "other"),
         "Sears Holdings (bankrupt 2018)": (1310067, "other"), "Apple (still listed)": (320193, "active")}


def exit_table() -> tuple[pd.DataFrame, pd.Timestamp]:
    cols = ["issuer_cik", "filing_date", "trans_date", "trans_code", "acq_disp", "shares", "shares_after",
            "owner_cik", "security_title"]
    d = pd.concat([pd.read_parquet(f, columns=cols) for f in sorted(glob.glob(str(config.PROCESSED / "insider_tx/*.parquet")))],
                  ignore_index=True)
    sec_end = d.filing_date.max()
    last = d.groupby("issuer_cik").filing_date.max().rename("last_filing")
    d = d.join(last, on="issuer_cik")
    tail = d[(d.filing_date >= d.last_filing - pd.Timedelta(days=30)) & d.trans_code.isin(["D", "U"])
             & (d.acq_disp == "D") & (d.shares.fillna(0) > 0)
             & d.security_title.fillna("").str.contains("common|ordinary|class a|class b", case=False)].copy()
    tail["zo"] = tail.owner_cik.where(tail.shares_after.fillna(-1) == 0)
    g = tail.groupby(["issuer_cik", "trans_date"]).agg(nz=("zo", "nunique"), share=("zo", lambda s: s.notna().mean()))
    nz = g[g.share >= 0.75].groupby("issuer_cik").nz.max()
    t = last.to_frame().join(nz.rename("n_zeroed")).fillna({"n_zeroed": 0})
    t["active"] = t.last_filing >= sec_end - pd.Timedelta(days=INACTIVE_DAYS)
    t["exit"] = np.where(t.active, "active", np.where(t.n_zeroed >= 3, "buyout", "other"))
    return t, sec_end


def _tip(m_o: float, n_o: int, n_m: int) -> dict:
    """Share of missing events that must hit the adverse extreme (rest = observed mean) to zero the mean."""
    if not n_m or m_o is None or not np.isfinite(m_o) or m_o == 0:
        return {"share_needed": None, "extreme": None, "mean_needed": None}
    x = BUST if m_o > 0 else BUYOUT
    f = -m_o * (n_o + n_m) / (n_m * (x - m_o))
    return {"share_needed": float(f), "extreme": "went bust (-100%)" if m_o > 0 else "bought out (+30%)",
            "mean_needed": float(-n_o * m_o / n_m)}


def _verdict(base: dict, sc: dict, direction: int) -> str:
    def state(s):
        if not s.get("n") or s.get("t") is None:
            return "none"
        if abs(s["t"]) < 1.96:
            return "insignificant"
        return "positive" if s["mean"] > 0 else "negative"
    b, s = state(base), state(sc)
    if b == s:
        return "holds"
    if b == "insignificant":
        return "becomes significant"
    if s == "insignificant":
        return "loses significance"
    return "flips sign"


def run() -> dict:
    ev = pd.read_parquet(config.PROCESSED / "insider_events_priced.parquet")
    se = pd.read_parquet(config.PROCESSED / "insider_signal_events.parquet",
                         columns=["signal", "event_id", "issuer_cik", "filing_date", f"exc_{PH}", "month"])
    exits, sec_end = exit_table()
    price_end = ev.entry_date.max()
    matured_by = min(price_end, sec_end) - pd.Timedelta(days=WINDOW_DAYS)

    miss = ev[~ev.has_price & (ev.filing_date >= config.EVENT_START) & (ev.filing_date <= matured_by)
              & (ev.vwap >= config.MIN_PRICE)].copy()
    miss = sg.signal_events(miss).join(exits, on="issuer_cik")
    miss["in_window"] = ~miss.active.fillna(True) & (miss.last_filing <= miss.filing_date + pd.Timedelta(days=WINDOW_DAYS))
    miss["month"] = miss.filing_date.dt.to_period("M").astype(str)

    obs = se[se.filing_date <= matured_by].dropna(subset=[f"exc_{PH}"])
    rows = []
    for s in sg.SIGNALS:
        o = obs[obs.signal == s.key]
        m = miss[miss.signal == s.key]
        w = m[m.in_window]
        base = summarize(o[f"exc_{PH}"].values, o["month"].values)
        row = {"key": s.key, "name": s.name, "direction": s.direction, "n_observed": int(len(o)),
               "n_unpriced": int(len(m)), "n_exit_in_window": int(len(w)),
               "n_exit_buyout": int((w.exit == "buyout").sum()), "n_exit_other": int((w.exit == "other").sum()),
               "assessable": s.key not in NEEDS_PRICE,
               "observed": {"mean": base.get("mean"), "t": base.get("t"), "n": base.get("n")}}
        if row["assessable"]:
            for name, val in (("bought_out", np.full(len(w), BUYOUT)), ("went_bust", np.full(len(w), BUST)),
                              ("evidence", np.where(w.exit == "buyout", BUYOUT, OTHER_EXIT))):
                v = np.concatenate([o[f"exc_{PH}"].values, val])
                c = np.concatenate([o["month"].values, w["month"].values])
                r = summarize(v, c)
                row[name] = {"mean": r.get("mean"), "t": r.get("t"), "n": r.get("n"),
                             "verdict": _verdict(base, r, s.direction)}
            row["tipping"] = _tip(base.get("mean"), len(o), len(m))
            row["actual_exit_share"] = float(len(w) / len(m)) if len(m) else None
        rows.append(row)

    ex = exits.join(pd.Series(True, index=ev[~ev.has_price].issuer_cik.unique(), name="unpriced"), how="left")
    unp = ex[ex.unpriced.fillna(False).astype(bool)]
    out = {
        "method": __doc__.strip(),
        "assumptions": {"window_days": WINDOW_DAYS, "inactive_after_days": INACTIVE_DAYS, "buyout_excess": BUYOUT,
                        "bust_excess": BUST, "other_exit_excess": OTHER_EXIT, "horizon": PH,
                        "sec_data_end": str(sec_end.date()), "matured_by": str(matured_by.date())},
        "unpriced_issuers": {k: int(v) for k, v in unp.exit.value_counts().items()},
        # Events priced from refreshed Bloomberg workbooks are observed, not bounded; 0 without Bloomberg files.
        "bloomberg_priced": {"events": int(ev.yahoo_symbol.fillna("").str.startswith("BBG-").sum()),
                             "issuers": int(ev.loc[ev.yahoo_symbol.fillna("").str.startswith("BBG-"), "issuer_cik"].nunique()),
                             "switch": config.BLOOMBERG},
        "priced_issuers": {k: int(v) for k, v in ex[~ex.unpriced.fillna(False).astype(bool)
                                                    & ex.index.isin(ev[ev.has_price].issuer_cik)].exit.value_counts().items()},
        "validation": [{"case": k, "expected": e, "detected": (exits.loc[c, "exit"] if c in exits.index else "absent"),
                        "last_filing": str(exits.loc[c, "last_filing"].date()) if c in exits.index else None}
                       for k, (c, e) in KNOWN.items()],
        "signals": rows,
    }
    out = json.loads(json.dumps(out, default=lambda x: None if isinstance(x, float) and not np.isfinite(x) else str(x)))
    (OUT / "survivorship.json").write_text(json.dumps(out))
    p = OUT / "summary.json"
    if p.exists():
        s = json.loads(p.read_text())
        s["survivorship"] = out
        p.write_text(json.dumps(s, default=str))
    log.info("survivorship: %s", {r["key"]: (r.get("evidence") or {}).get("verdict") for r in rows})
    return out


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run()
