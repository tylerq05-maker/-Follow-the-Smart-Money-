"""Symbol <-> CIK map for every priced stock the project uses (insiders, 13F, crowd)."""
from __future__ import annotations

import pandas as pd

from .. import config
from ..sources import prices


def symbol_ciks() -> pd.DataFrame:
    """One CIK per Yahoo symbol. Verified insider mappings win; otherwise the most frequent pairing."""
    rec = pd.read_parquet(config.PROCESSED / "symbol_reconciliation.parquet")
    a = rec[rec.usable.fillna(False)][["yahoo_symbol", "issuer_cik"]].assign(pri=0)
    parts = [a]
    for f in ("f13_stock_events", "wiki_attention_events"):
        p = config.PROCESSED / f"{f}.parquet"
        if p.exists():
            d = pd.read_parquet(p, columns=["yahoo_symbol", "issuer_cik"]).dropna()
            parts.append(d.groupby(["yahoo_symbol", "issuer_cik"]).size().rename("cnt").reset_index()
                         .assign(pri=1).drop(columns="cnt"))
    m = pd.concat(parts, ignore_index=True).dropna()
    m["issuer_cik"] = m.issuer_cik.astype(int)
    m = m.sort_values(["yahoo_symbol", "pri"]).drop_duplicates("yahoo_symbol")
    m = m[m.yahoo_symbol.map(lambda s: prices.path(s).exists())]
    return m.rename(columns={"issuer_cik": "cik"})[["yahoo_symbol", "cik"]].reset_index(drop=True)
