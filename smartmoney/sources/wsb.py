"""r/wallstreetbets daily activity index (Arctic Shift Reddit archive, aggregate endpoint).

Only subreddit-wide daily post and comment counts are used: Reddit's own API refuses this
environment and the archive's post-level search times out, so ticker mentions are not measured.
Counts for UTC day d are treated as public on d + 1.
"""
from __future__ import annotations

import logging

import pandas as pd

from .. import config, http

log = logging.getLogger(__name__)
URL = "https://arctic-shift.photon-reddit.com/api/time_series"
PATH = config.PROCESSED / "wsb_activity.parquet"
UA = {"User-Agent": "FollowTheSmartMoney/0.3 (academic research project)"}


def _series(kind: str) -> pd.Series:
    end = (pd.Timestamp.utcnow() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    r = http.get(URL, params={"key": f"r/wallstreetbets/{kind}/count", "precision": "day", "after": "2012-01-01",
                              "before": end}, headers=UA, timeout=120)
    d = r.json()["data"]
    s = pd.Series({pd.to_datetime(x["date"], unit="s").normalize(): x["value"] for x in d}, name=kind)
    return s.sort_index()


def build() -> pd.DataFrame:
    df = pd.concat([_series("posts"), _series("comments")], axis=1).asfreq("D").fillna(0)
    df.index.name = "date"
    df = df.reset_index()
    df.to_parquet(PATH, index=False)
    log.info("WSB activity: %d days, %s to %s", len(df), df.date.min().date(), df.date.max().date())
    return df


def load() -> pd.DataFrame:
    return pd.read_parquet(PATH) if PATH.exists() else build()
