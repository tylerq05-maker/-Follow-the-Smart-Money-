"""Survivorship bounds: exit detection on known companies and the tipping-point algebra."""
import numpy as np

from smartmoney.research import survivorship as sv
from tests.conftest import needs_data


def test_tipping_point_zeroes_the_mean():
    m_o, n_o, n_m = 0.02, 1000, 400
    t = sv._tip(m_o, n_o, n_m)
    f = t["share_needed"]
    # f of the missing go bust (-100%), the rest match the observed mean -> pooled mean is zero
    pooled = (n_o * m_o + n_m * ((1 - f) * m_o + f * sv.BUST)) / (n_o + n_m)
    assert abs(pooled) < 1e-12
    s = sv._tip(-0.01, 1000, 400)  # negative result: adverse extreme is a buyout
    f = s["share_needed"]
    assert abs((1000 * -0.01 + 400 * ((1 - f) * -0.01 + f * sv.BUYOUT)) / 1400) < 1e-12
    assert sv._tip(0.0, 10, 10)["share_needed"] is None


def test_verdicts():
    base = {"n": 100, "mean": -0.01, "t": -2.5}
    assert sv._verdict(base, {"n": 110, "mean": -0.009, "t": -2.1}, -1) == "holds"
    assert sv._verdict(base, {"n": 110, "mean": -0.004, "t": -1.1}, -1) == "loses significance"
    assert sv._verdict(base, {"n": 110, "mean": 0.02, "t": 2.4}, -1) == "flips sign"


@needs_data
def test_exit_detector_known_companies():
    t, end = sv.exit_table()
    for case, (cik, expected) in sv.KNOWN.items():
        assert t.loc[cik, "exit"] == expected, case
    assert np.isfinite(t.n_zeroed).all()
