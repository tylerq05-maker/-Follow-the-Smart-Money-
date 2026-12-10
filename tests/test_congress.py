"""Congress (STOCK Act PTR) parsing, classification and timing tests. Fixtures are text extracted from real
House PTRs (pdftotext -raw) in both the older and newer layouts."""
import numpy as np
import pandas as pd
import pytest

from smartmoney.sources import congress as C

OLD = """PerioDic tranSaction rePort
filer information
name: Hon. Brad Ashford
State/District: NE02
tranSactionS
iD owner asset transaction
type
Date notification
Date
amount
SP 3M Company (MMM) S 03/29/2016 03/29/2016 $15,001 - $50,000
FILINg STATUS: New
SUBHoLDINg oF: Ann Ashford Stock Account
JT Apache Corporation (APA) S 03/28/2016 03/28/2016 $1,001 - $15,000
FILINg STATUS: New
SUBHoLDINg oF: Eleanor and Brad Joint Account
aSSet claSS DetailS
Ann Ashford Stock Account (owner: SP)
"""

NEW = """P T R
F I
Name: Hon. Richard W. Allen
State/District: GA12
T
ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
SP Johnson & Johnson Common Stock
(JNJ) [ST]
S 06/13/2024 07/03/2024 $15,001 -
$50,000
F S : New
S O : R.W. Allen & Associates, Inc.
US Treasury Bill 912797HP5 [GS] P 06/25/2024 07/03/2024 $250,001 -
$500,000
F S : New
S O : SCH1
Filing ID #20025411
ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
Apple Inc. (AAPL) [OP] P 06/20/2024 07/03/2024 $1,000,001 - $5,000,000
F S : New
D : Purchased 100 call options with a strike price of $150
and an expiration date of 1/17/2025
NVIDIA Corporation (NVDA) [ST] P 06/21/2024 07/03/2024 Over $50,000,000
F S : New
* For the complete list of asset type abbreviations, please visit https://fd.house.gov/reference/asset-type-codes.aspx.
I V D
"""

GLITCH = """ID Owner Asset Transaction
Type
Date Notification
Date
Amount Cap.
Gains >
$200?
JT aDTRaN, Inc. (aDTN) [sT] s 01/02/2020 01/02/2020 $1,001 - $15,000 g
f
e
FIlINg sTaTus: New
DEsCRIPTIoN: This stock was inherited on 11/29/2019
sP Cadence Design systems, Inc.
(CDNs) [sT]
P 01/02/2020 01/02/2020 $1,001 - $15,000
FIlINg sTaTus: New
"""


def test_parse_old_layout():
    r = C.parse_ptr(OLD)
    assert [x["ticker"] for x in r] == ["MMM", "APA"]
    assert [x["owner"] for x in r] == ["SP", "JT"]
    assert r[0]["tx_type"] == "S" and r[0]["trade_date"] == pd.Timestamp("2016-03-29")
    assert (r[0]["amount_lo"], r[0]["amount_hi"], r[0]["amount_mid"]) == (15001, 50000, 32500.5)


def test_parse_new_layout_wrapped_amounts_and_repeated_header():
    r = C.parse_ptr(NEW)
    assert len(r) == 4  # the repeated page header must not swallow or split a transaction
    jnj, tb, aapl, nvda = r
    assert jnj["ticker"] == "JNJ" and jnj["asset_code"] == "ST" and jnj["owner"] == "SP"
    assert (jnj["amount_lo"], jnj["amount_hi"]) == (15001, 50000)  # amount wrapped over two lines
    assert jnj["notification_date"] == pd.Timestamp("2024-07-03")
    assert tb["ticker"] is None and tb["asset_code"] == "GS" and tb["owner"] == "SELF"
    assert aapl["asset_code"] == "OP"
    assert nvda["amount_lo"] == 50_000_001 and nvda["amount_hi"] is None and nvda["amount_mid"] == 50_000_001


def test_parse_font_glitches_case_insensitive():
    r = C.parse_ptr(GLITCH)
    assert [x["ticker"] for x in r] == ["ADTN", "CDNS"]
    assert [x["tx_type"] for x in r] == ["S", "P"]
    assert [x["owner"] for x in r] == ["JT", "SP"] and r[0]["asset_code"] == "ST"
    assert "inherited" not in r[1]["asset"]  # annotation text must not leak into the next asset


def test_amount_parsing():
    assert C.parse_amount("$1,001 - $15,000") == (1001, 15000)
    assert C.parse_amount("Spouse/DC Over $1,000,000") == (1_000_001, None)
    assert C.parse_amount("$767") == (767, None)  # some members report exact values
    assert C.midpoint(1001, 15000) == 8000.5 and C.midpoint(767, None) == 767


def _frame(rows):
    d = pd.DataFrame(rows)
    d["filing_date"] = pd.Timestamp("2024-07-10")
    return C.classify(d)


def test_classify_reason_codes():
    base = dict(owner="SELF", trade_date=pd.Timestamp("2024-06-20"), notification_date=pd.NaT,
                amount_lo=1001, amount_hi=15000, amount_mid=8000.5)
    d = _frame([
        dict(base, asset="Apple Inc. (AAPL) [ST]", ticker="AAPL", asset_code="ST", tx_type="P"),
        dict(base, asset="Apple Inc. (AAPL) [OP]", ticker="AAPL", asset_code="OP", tx_type="P"),
        dict(base, asset="SPDR S&P 500 (SPY) [EF]", ticker="SPY", asset_code="EF", tx_type="P"),
        dict(base, asset="US Treasury Bill [GS]", ticker=None, asset_code="GS", tx_type="P"),
        dict(base, asset="Old Co (OLD) [ST]", ticker="OLD", asset_code="ST", tx_type="E"),
        dict(base, asset="Vanguard Total Stock Market Index Fund (VTI)", ticker="VTI", asset_code=None, tx_type="S"),
        dict(base, asset="Microsoft call options (MSFT)", ticker="MSFT", asset_code=None, tx_type="P"),
        dict(base, asset="Some Co (SOM) [ST]", ticker="SOM", asset_code="ST", tx_type="P",
             trade_date=pd.Timestamp("2024-08-01")),  # traded after the filing date: impossible
    ])
    assert d.exclude_reason.tolist() == ["", "OPTION", "FUND_ETF", "BOND", "EXCHANGE", "FUND_ETF", "OPTION", "BAD_DATE"]
    assert d.side.tolist()[:5] == ["buy"] * 4 + ["exchange"] and d.side.iloc[5] == "sell"
    assert d.lag_days.iloc[0] == 20


def test_spouse_flag_and_owner_kind():
    base = dict(asset="X (X) [ST]", ticker="X", asset_code="ST", tx_type="P", trade_date=pd.Timestamp("2024-07-01"),
                notification_date=pd.NaT, amount_lo=1001, amount_hi=15000, amount_mid=8000.5)
    d = _frame([dict(base, owner=o) for o in ("SELF", "SP", "JT", "DC")])
    assert d.spouse.tolist() == [False, True, False, False]
    assert d.owner_kind.tolist() == ["member", "spouse", "joint", "dependent"]


@pytest.mark.skipif(not C.TRADES_PATH.exists(), reason="congress trades not built")
def test_built_trades_are_keyed_on_filing_date():
    d = C.load()
    inc = d[d.include]
    assert (inc.filing_date >= inc.trade_date).all()  # a trade can never be public before it happened
    assert inc.yahoo_symbol.notna().all() and inc.issuer_cik.notna().all()
    assert set(inc.side) <= {"buy", "sell"} and (inc.asset_kind == "stock").all()
