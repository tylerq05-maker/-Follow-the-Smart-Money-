"""Reddit ticker-mention rules: common-word tickers need a $cashtag or the company's name in the same post."""
import pandas as pd
from smartmoney.sources import reddit as R

TICKERS = {"GME", "IT", "ALL", "CAT", "A", "AAPL", "TSLA", "DD", "ON"}
STEMS = {"GME": "gamestop", "IT": "gartner", "ALL": "allstate", "CAT": "caterpillar", "A": "agilent",
         "AAPL": "apple", "TSLA": "tesla", "DD": "dupont", "ON": "onsemi"}


def found(text):
    return dict(R.find_mentions(text, TICKERS, STEMS))


def test_plain_caps_ticker_counts():
    assert found("GME to the moon, holding TSLA too") == {"GME": "caps", "TSLA": "caps"}


def test_common_words_need_cashtag_or_context():
    assert found("IT IS ALL OVER, my CAT ate my DD") == {}
    assert found("Loading up on $CAT and $ALL before earnings") == {"CAT": "cashtag", "ALL": "cashtag"}
    assert found("CAT beat estimates; Caterpillar guided higher") == {"CAT": "context"}


def test_single_letters_and_lowercase_are_not_tickers():
    assert found("A stock I like is aapl and gme") == {}
    assert found("Agilent (A) is cheap") == {}  # one-letter tickers only ever count as a cashtag
    assert found("Agilent $A is cheap") == {"A": "cashtag"}


def test_unknown_tickers_and_finance_slang_ignored():
    assert found("YOLO on the IPO, CEO says EPS beat; $ZZZZ") == {}


def test_public_date_convention():
    import pandas as pd
    d = pd.Series(pd.to_datetime(["2021-01-27", "2021-01-29"]))  # Wed, Fri
    assert ((d + pd.offsets.BDay(1)).dt.strftime("%a") == ["Thu", "Mon"]).all()


def test_coverage_drops_barely_downloaded_subreddit(tmp_path, monkeypatch):
    # A subreddit with only a month or two must not shrink the study window for the others.
    from smartmoney.sources import reddit
    monkeypatch.setattr(reddit, "ROOT", tmp_path)
    monkeypatch.setattr(reddit, "SUBS", ("a", "b", "c"))
    monkeypatch.setattr(reddit, "FIRST_MONTH", "2012-01")
    for sub, n in (("a", 36), ("b", 30), ("c", 1)):
        (tmp_path / sub).mkdir()
        for m in pd.period_range("2012-01", periods=n, freq="M"):
            (tmp_path / sub / f"{m}.parquet").write_bytes(b"")
    cov = reddit.coverage()
    assert cov["used"] == ["a", "b"] and cov["excluded"] == ["c"]
    assert cov["common_end_month"] == "2014-06" and cov["common_end"] == "2014-07-01"
