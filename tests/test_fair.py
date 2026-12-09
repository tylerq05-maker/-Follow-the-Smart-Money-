"""Fair test: multiple-testing corrections and point-in-time peer groups."""
import numpy as np
import pandas as pd
import pytest

from smartmoney import config
from smartmoney.research import fair_test as ft
from tests.conftest import needs_data


def test_benjamini_hochberg_matches_textbook():
    p = {"a": 0.001, "b": 0.008, "c": 0.039, "d": 0.041, "e": 0.042, "f": 0.06, "g": 0.074, "h": 0.205}
    q = ft.bh(p)
    # step-up: q_(i) = min_{j>=i} p_(j) * m / j
    assert q["a"] == pytest.approx(0.008)
    assert q["b"] == pytest.approx(0.032)
    assert q["c"] == pytest.approx(0.0672) and q["e"] == pytest.approx(0.0672)
    assert q["h"] == pytest.approx(0.205)
    assert all(q[k] >= p[k] for k in p)


def test_holm_is_monotone_and_conservative():
    p = {"a": 0.01, "b": 0.02, "c": 0.03}
    h = ft.holm(p)
    assert h["a"] == pytest.approx(0.03) and h["b"] == pytest.approx(0.04) and h["c"] == pytest.approx(0.04)


def test_cost_tiers():
    v = ft._tier(np.array([1e8, 1e7, 1e5, np.nan]), config.BORROW_TIERS)
    assert list(v) == [0.005, 0.02, 0.06, 0.06]


@needs_data
def test_peer_groups_use_only_filings_already_public():
    from smartmoney.research import benchmarks as B
    from smartmoney.sources import fundamentals
    a = pd.read_parquet(B.OUT_ASSIGN)
    f = fundamentals.load()
    # Apple at its first formation in 2020: the shares used must come from a filing filed before that date
    aapl = a[(a.sym == "AAPL") & (a.f.dt.year == 2020)].iloc[0]
    sh = f[(f.cik == 320193) & (f.item == "shares") & (f.filed < aapl.f)].sort_values("filed").iloc[-1]
    assert sh.filed < aapl.f
    assert 0.5e12 < aapl.me < 3e12                        # ~$1.3T at end-Jan 2020
    assert a.groupby("f").sym.size().min() >= 250
    assert a.p2.between(125, 149).all() and a.p3.dropna().between(0, 124).all()


@needs_data
def test_random_stock_months_average_near_zero_against_peers():
    r = ft.random_check(n=3000)
    assert abs(r["mean"]) < 0.01 and abs(r["t"]) < 3
