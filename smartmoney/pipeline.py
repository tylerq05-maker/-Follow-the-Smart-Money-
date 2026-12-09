"""Command-line orchestration of the research pipeline.

    python -m smartmoney.pipeline ingest      # SEC bulk Form 3/4/5 -> data/processed/insider_tx
    python -m smartmoney.pipeline signals     # classify trades, build point-in-time events
    python -m smartmoney.pipeline reference   # CIK<->ticker map, company metadata
    python -m smartmoney.pipeline prices      # daily prices for the insider universe + benchmarks
    python -m smartmoney.pipeline insiders    # events, signals, forward returns, research results
    python -m smartmoney.pipeline survivorship # bounds for delisted / unpriced companies (also run by insiders)
    python -m smartmoney.pipeline ingest13f   # SEC 13F data sets -> data/processed/f13_holdings
    python -m smartmoney.pipeline build13f    # CUSIP mapping, manager classes, position changes
    python -m smartmoney.pipeline institutions  # 13F research results
    python -m smartmoney.pipeline wiki        # Wikidata ticker->article + daily Wikipedia pageviews
    python -m smartmoney.pipeline wsb         # r/wallstreetbets daily activity (Arctic Shift archive)
    python -m smartmoney.pipeline stocktwits  # author-labelled Stocktwits messages (sentiment validation set)
    python -m smartmoney.pipeline sentiment   # train + validate the sentiment model
    python -m smartmoney.pipeline crowd       # attention research results
    python -m smartmoney.pipeline fundamentals  # point-in-time shares + book equity (SEC XBRL company facts)
    python -m smartmoney.pipeline fair        # peer-group benchmarks + the site-wide fair test
    python -m smartmoney.pipeline synthesis   # disagreement engine, lead-lag, cross-source scoreboard
    python -m smartmoney.pipeline all
"""
from __future__ import annotations

import argparse
import logging
import time
from concurrent.futures import ProcessPoolExecutor

from . import config

log = logging.getLogger("smartmoney")


def _ingest_one(yq):
    from .sources import sec_insider_bulk as b
    y, q = yq
    dest = b.OUT_DIR / f"{y}q{q}.parquet"
    if dest.exists():
        return yq, "cached"
    z = b.download(y, q)
    if z is None:
        return yq, "unpublished"
    df = b.normalise_quarter(z)
    b.OUT_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(dest, index=False)
    return yq, len(df)


def cmd_ingest(args) -> None:
    from .sources import sec_insider_bulk as b
    qs = list(b.quarters())
    with ProcessPoolExecutor(args.workers) as ex:
        for yq, res in ex.map(_ingest_one, qs):
            log.info("ingest %sq%s -> %s", *yq, res)


def cmd_reference(args) -> None:
    from .sources import sec_reference
    sec_reference.build_reference()


def cmd_prices(args) -> None:
    from .sources import prices
    prices.build_universe_prices(workers=args.workers)


def cmd_signals(args) -> None:
    """Classified trades + point-in-time events + data-quality report (always written together)."""
    import json
    from .insiders import signals as sg
    tx, dq = sg.build_classified()
    (config.PROCESSED / "insider_dq.json").write_text(json.dumps(dq, default=str))
    sg.build_events(tx).to_parquet(sg.EVENTS_PATH, index=False)


def cmd_insiders(args) -> None:
    from .research import insider_study
    insider_study.run()
    from .research import survivorship
    survivorship.run()


def cmd_survivorship(args) -> None:
    from .research import survivorship
    survivorship.run()


def cmd_ingest13f(args) -> None:
    from .sources import sec_13f
    with ProcessPoolExecutor(args.workers) as ex:
        for name, res in ex.map(sec_13f.ingest_one, sec_13f.list_files()):
            log.info("13F %s -> %s", name, res)


def cmd_build13f(args) -> None:
    from .institutions import build
    build.build()


def cmd_institutions(args) -> None:
    from .research import institution_study
    institution_study.run()


def cmd_wiki(args) -> None:
    from .sources import wikipedia
    wikipedia.build(workers=1)


def cmd_wsb(args) -> None:
    from .sources import wsb
    wsb.build()


def cmd_stocktwits(args) -> None:
    from .sources import stocktwits_labels
    stocktwits_labels.collect()


def cmd_sentiment(args) -> None:
    from .research import sentiment
    sentiment.run()


def cmd_crowd(args) -> None:
    from .research import crowd_study
    crowd_study.run()


def cmd_fundamentals(args) -> None:
    from .research.universe import symbol_ciks
    from .sources import fundamentals
    fundamentals.build(symbol_ciks().cik.tolist())


def cmd_fair(args) -> None:
    from .research import benchmarks, fair_test
    benchmarks.build()
    fair_test.run()


def cmd_congress(args) -> None:
    from .research import congress_study
    from .sources import congress
    congress.build()
    congress_study.run()


def cmd_reddit(args) -> None:
    from .research import crowd_study
    from .sources import reddit
    reddit.fetch_all()
    reddit.build_mentions()
    crowd_study.run()


def cmd_bloomberg(args) -> None:
    """Write Bloomberg Excel templates; ingest any refreshed workbooks found in data/bloomberg/."""
    from .sources import bloomberg_news, bloomberg_prices
    bloomberg_prices.make_workbooks()
    bloomberg_news.make_workbooks()
    if config.BLOOMBERG == "on" and not (bloomberg_prices.available() or bloomberg_news.available()):
        log.warning("SMARTMONEY_BLOOMBERG=on but no refreshed workbooks were found in %s", config.BLOOMBERG_DIR)
    if bloomberg_prices.ingest().shape[0]:
        cmd_insiders(args)  # re-price insider events (survivorship bounds then cover only what is still missing)
    if bloomberg_news.ingest().shape[0]:
        cmd_crowd(args)


def cmd_synthesis(args) -> None:
    from .research import synthesis
    synthesis.run()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["ingest", "signals", "reference", "prices", "insiders", "survivorship", "ingest13f", "build13f", "institutions", "wiki", "wsb", "stocktwits", "sentiment", "crowd", "congress", "reddit", "bloomberg", "synthesis", "fundamentals", "fair", "all"])
    p.add_argument("--workers", type=int, default=3)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    t = time.time()
    steps = ["ingest", "signals", "reference", "prices", "insiders", "ingest13f", "build13f", "institutions", "wiki", "wsb", "reddit", "crowd", "congress", "bloomberg", "synthesis", "fundamentals", "fair"] if a.command == "all" else [a.command]
    for s in steps:
        globals()[f"cmd_{s}"](a)
    log.info("done in %.0fs", time.time() - t)


if __name__ == "__main__":
    main()
