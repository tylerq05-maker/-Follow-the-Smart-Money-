"""Sentiment model tests: text handling, and an honest out-of-time evaluation."""
import json

import pytest

from smartmoney import config
from smartmoney.research.sentiment import clean, lexicon_score, prepare

RESULTS = config.RESULTS / "sentiment" / "summary.json"


def test_tickers_urls_numbers_are_masked():
    t = clean("$GME to $40 🚀 see https://example.com/x up 12%")
    assert "gme" not in t and "$cashtag" in t and "url" in t and "example" not in t and "num" in t and "🚀" in t


@pytest.mark.parametrize("text,sign", [
    ("$GME to the moon 🚀🚀", 1), ("not bullish on $AAPL here", -1), ("no calls, I am out", -1),
    ("loading shares, breakout coming", 1), ("bagholders getting rugged, dump incoming", -1),
])
def test_lexicon_direction_and_negation(text, sign):
    assert (lexicon_score(clean(text)) > 0) == (sign > 0) and lexicon_score(clean(text)) != 0


def test_quality_filter_removes_duplicates_and_bots():
    import pandas as pd
    rows = [{"id": i, "user_id": 1, "body": "$X buy now!!", "label": "Bullish", "created_at": pd.Timestamp("2026-01-01")}
            for i in range(25)]
    rows += [{"id": 100, "user_id": 2, "body": "great quarter for $Y, adding", "label": "Bullish", "created_at": pd.Timestamp("2026-01-02")},
             {"id": 101, "user_id": 3, "body": "ok", "label": None, "created_at": pd.Timestamp("2026-01-02")}]
    kept, q = prepare(pd.DataFrame(rows))
    assert list(kept.id) == [100] and q["bot_accounts"] == 1 and q["too_short"] == 1


@pytest.mark.skipif(not RESULTS.exists(), reason="run `python -m smartmoney.pipeline sentiment` first")
def test_model_is_evaluated_out_of_time_and_beats_baselines():
    s = json.loads(RESULTS.read_text())
    assert s["data"]["train_period"][1] <= s["data"]["test_period"][0]          # no future data in training
    r = s["results"]["all_test"]
    assert r["model"]["macro_f1"] > r["majority"]["macro_f1"] + 0.1
    assert r["model"]["macro_f1"] > r["lexicon"]["macro_f1"]
    assert r["model"]["auc"] > 0.7
