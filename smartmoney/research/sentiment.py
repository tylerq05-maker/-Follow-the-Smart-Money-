"""Crowd sentiment model, validated against author-labelled Stocktwits messages.

Labels: authors' own Bullish/Bearish tags. Evaluation is out-of-time (train on older messages,
test on the newest 25%) and also reported for authors never seen in training, so the score
reflects how the model would do on tomorrow's posts by new people. Ticker symbols are masked so
the model learns language, not which stocks were popular. Three models are compared:
  1. majority class (always 'Bullish'),
  2. a transparent finance + retail-slang lexicon with negation handling,
  3. TF-IDF (words + character n-grams, emojis kept) + logistic regression, C chosen by
     cross-validation on the training set only.
"""
from __future__ import annotations

import json
import logging
import re

import numpy as np
import pandas as pd

from .. import config

log = logging.getLogger(__name__)
OUT = config.RESULTS / "sentiment"
MODEL_PATH = config.PROCESSED / "sentiment_model.joblib"

BULL = set("""moon mooning moonshot rocket rockets 🚀 calls call long longs buy buying bought bull bullish breakout rip ripping
squeeze squeezing tendies undervalued load loading loaded adding add higher up green beat beats upgrade strong 💎 🙌 ath
rally rallying bounce bouncing send sending lfg hold holding hodl cheap accumulate accumulating runner running fly flying
explode exploding pump 📈 🔥 💰 win winning gap""".split())
BEAR = set("""puts put short shorts shorting sell selling sold dump dumping dumped bear bearish crash crashing drop dropping
tank tanking overvalued red down miss misses downgrade weak bagholder bagholders bags rug rugpull 📉 🐻 fade fading lower
bubble scam dilution offering bankrupt bankruptcy fraud collapse plunge plunging sink sinking trap exit overbought
lose losing loss""".split())
NEG = {"not", "no", "never", "dont", "don't", "isnt", "isn't", "wont", "won't", "cant", "can't", "aint", "ain't", "without"}
_TOKEN = re.compile(r"\$cashtag|[a-z0-9']+|[\U0001F300-\U0001FAFF☀-➿]")


def clean(text: str) -> str:
    t = text.lower()
    t = re.sub(r"https?://\S+", " url ", t)
    t = re.sub(r"\$[a-z][a-z.\-]{0,6}\b", " $cashtag ", t)     # mask tickers: learn language, not symbols
    t = re.sub(r"\d+(\.\d+)?%?", " num ", t)
    return re.sub(r"\s+", " ", t).strip()


def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def lexicon_score(text: str) -> int:
    toks, score = tokens(text), 0
    for i, w in enumerate(toks):
        s = 1 if w in BULL else -1 if w in BEAR else 0
        if s and any(t in NEG for t in toks[max(0, i - 3):i]):
            s = -s                                                    # "not bullish", "no calls"
        score += s
    return score


def prepare(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    d = df.copy()
    d["text"] = d["body"].fillna("").map(clean)
    n0 = len(d)
    d = d[d["text"].map(lambda t: len(tokens(t)) >= 2)]
    n_short = n0 - len(d)
    dup = d.duplicated("text", keep="first")
    # Bot-like accounts: many messages, mostly duplicates of each other.
    by_user = d.assign(dup=dup).groupby("user_id").agg(n=("id", "size"), dup_share=("dup", "mean"))
    bots = set(by_user[(by_user.n >= 20) & (by_user.dup_share >= 0.5)].index)
    d = d[~dup & ~d.user_id.isin(bots)]
    return d, {"raw": n0, "too_short": int(n_short), "duplicates": int(dup.sum()), "bot_accounts": len(bots), "kept": len(d)}


def _metrics(y: np.ndarray, p: np.ndarray, prob: np.ndarray | None = None) -> dict:
    from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score,
                                 precision_recall_fscore_support, roc_auc_score)
    pr, rc, f1, sup = precision_recall_fscore_support(y, p, labels=[1, 0], zero_division=0)
    cm = confusion_matrix(y, p, labels=[1, 0])
    out = {"n": int(len(y)), "accuracy": float(accuracy_score(y, p)), "balanced_accuracy": float(balanced_accuracy_score(y, p)),
           "macro_f1": float(f1_score(y, p, average="macro", zero_division=0)),
           "bullish": {"precision": float(pr[0]), "recall": float(rc[0]), "f1": float(f1[0]), "support": int(sup[0])},
           "bearish": {"precision": float(pr[1]), "recall": float(rc[1]), "f1": float(f1[1]), "support": int(sup[1])},
           "confusion": {"labels": ["Bullish", "Bearish"], "matrix": cm.tolist()}}
    if prob is not None and len(set(y)) == 2:
        out["auc"] = float(roc_auc_score(y, prob))
    return out


def build_model():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline
    feats = FeatureUnion([
        ("words", TfidfVectorizer(tokenizer=tokens, token_pattern=None, lowercase=False, ngram_range=(1, 2),
                                  min_df=2, sublinear_tf=True)),
        ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=3, sublinear_tf=True, max_features=60000)),
    ])
    return Pipeline([("features", feats), ("clf", LogisticRegression(class_weight="balanced", max_iter=3000))])


def run() -> dict:
    import joblib
    from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
    from ..sources import stocktwits_labels as st
    OUT.mkdir(parents=True, exist_ok=True)
    raw = st.load()
    data, quality = prepare(raw)
    lab = data[data.label.isin(["Bullish", "Bearish"])].sort_values("created_at").reset_index(drop=True)
    lab["y"] = (lab.label == "Bullish").astype(int)
    cut = int(len(lab) * 0.75)
    train, test = lab.iloc[:cut], lab.iloc[cut:]
    unseen = test[~test.user_id.isin(set(train.user_id))]
    log.info("sentiment: %d labelled (%d train / %d test, %d test msgs by unseen authors)", len(lab), len(train), len(test), len(unseen))

    gs = GridSearchCV(build_model(), {"clf__C": [0.3, 1.0, 3.0, 10.0]}, scoring="f1_macro",
                      cv=TimeSeriesSplit(n_splits=4), n_jobs=2)
    gs.fit(train.text, train.y)
    model = gs.best_estimator_
    prob = model.predict_proba(test.text)[:, 1]
    pred = (prob >= 0.5).astype(int)
    lex = np.array([lexicon_score(t) for t in test.text])
    lex_pred = np.where(lex != 0, (lex > 0).astype(int), 1)        # no lexicon words -> majority class
    majority = int(train.y.mean() >= 0.5)

    def subset(mask):
        return {"majority": _metrics(test.y.values[mask], np.full(mask.sum(), majority)),
                "lexicon": _metrics(test.y.values[mask], lex_pred[mask]),
                "model": _metrics(test.y.values[mask], pred[mask], prob[mask])}

    all_m = np.ones(len(test), bool)
    unseen_m = test.user_id.isin(unseen.user_id).values

    # Most informative features (word n-grams only, for readability).
    vec = model.named_steps["features"].transformer_list[0][1]
    coef = model.named_steps["clf"].coef_[0][:len(vec.vocabulary_)]
    names = np.array(sorted(vec.vocabulary_, key=vec.vocabulary_.get))
    order = np.argsort(coef)
    top_bull = [{"term": names[i], "weight": float(coef[i])} for i in order[::-1][:15]]
    top_bear = [{"term": names[i], "weight": float(coef[i])} for i in order[:15]]

    # Error analysis: confident mistakes (where sarcasm and context live).
    t2 = test.assign(prob=prob, pred=pred)
    wrong = t2[t2.pred != t2.y].assign(conf=lambda d: (d.prob - 0.5).abs()).sort_values("conf", ascending=False)
    errors = [{"text": r.body[:220], "label": r.label, "model_bullish_prob": float(r.prob)} for r in wrong.head(10).itertuples()]

    # Does the model transfer to UNtagged messages? Compare, per symbol, the model's mean bullish probability on
    # untagged messages with the tagged bullish share (both measured in the test period).
    tp = data[data.created_at >= test.created_at.min()]
    untag = tp[tp.label.isna()]
    sym = pd.DataFrame({"tagged_share": test.groupby("symbol").y.mean(), "n_tagged": test.groupby("symbol").size()})
    if len(untag):
        sym["model_on_untagged"] = pd.Series(model.predict_proba(untag.text)[:, 1], index=untag.index).groupby(untag.symbol).mean()
        sym["n_untagged"] = untag.groupby("symbol").size()
    sym = sym.dropna()
    sym = sym[(sym.n_tagged >= 15) & (sym.n_untagged >= 15)]
    transfer = {"n_symbols": int(len(sym)),
                "correlation": float(sym.tagged_share.corr(sym.model_on_untagged)) if len(sym) > 3 else None,
                "points": [{"symbol": s, **{k: float(v) for k, v in r.items()}} for s, r in sym.iterrows()]}

    model.fit(lab.text, lab.y)                                        # final model on all labelled data for the Radar
    joblib.dump(model, MODEL_PATH)
    summary = {
        "generated": pd.Timestamp.now().isoformat(timespec="seconds"),
        "data": {"messages_collected": int(len(raw)), "symbols": int(raw.symbol.nunique()),
                 "period": [str(raw.created_at.min())[:16], str(raw.created_at.max())[:16]],
                 "quality_filter": quality, "labelled": int(len(lab)), "bullish_share": float(lab.y.mean()),
                 "train": int(len(train)), "test": int(len(test)), "test_unseen_authors": int(len(unseen)),
                 "train_period": [str(train.created_at.min())[:16], str(train.created_at.max())[:16]],
                 "test_period": [str(test.created_at.min())[:16], str(test.created_at.max())[:16]]},
        "chosen_C": float(gs.best_params_["clf__C"]),
        "results": {"all_test": subset(all_m), "unseen_authors": subset(unseen_m)},
        "lexicon_coverage": float((lex != 0).mean()),
        "top_bullish_terms": top_bull, "top_bearish_terms": top_bear, "errors": errors, "transfer": transfer,
        "limitations": [
            "Labels are authors' own tags; authors who tag may write differently from those who do not.",
            "Stocktwits only serves recent messages, so the data covers days, not years; the model is validated "
            "for current language, not for 2021-era posts.",
            "Sarcasm is not modelled explicitly; confident errors are shown so it can be judged.",
            "The sentiment model is not used in any backtest: there is no historical message archive to test it on."],
    }
    (OUT / "summary.json").write_text(json.dumps(summary, default=str))
    m = summary["results"]["all_test"]
    log.info("sentiment model: macro-F1 %.3f (lexicon %.3f, majority %.3f), AUC %.3f",
             m["model"]["macro_f1"], m["lexicon"]["macro_f1"], m["majority"]["macro_f1"], m["model"].get("auc", float("nan")))
    return summary


def score_messages(texts: list[str]) -> np.ndarray | None:
    """Bullish probability for raw message texts using the saved model (None if not trained)."""
    if not MODEL_PATH.exists() or not texts:
        return None
    import joblib
    return joblib.load(MODEL_PATH).predict_proba([clean(t) for t in texts])[:, 1]
