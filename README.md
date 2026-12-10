# Follow the Smart Money?

**Does following corporate insiders, institutional investors or the crowd generate investment alpha?**

An institutional-style research platform that tests the question on look-ahead-free terms: *what was knowable, when it became public, and what happened next.* It has a Python research engine, a FastAPI service and a React research terminal.

| Phase | Source | Status |
|---|---|---|
| 1 | Corporate insiders (SEC Form 4) | **Complete** |
| 2 | Institutions (SEC Form 13F) | **Complete** |
| 3 | The crowd: Wikipedia attention · per-ticker Reddit mentions and sentiment | **Complete** (Reddit covers 2012–2020, see below) |
| 4 | News · Google Trends | **Blocked**: GDELT and Google Trends are unreachable from the build environment |
| 5 | Disagreement engine · Who moves first? · cross-source scoreboard | **Complete** |
| 6 | AI research summaries | Needs an `ANTHROPIC_API_KEY`; all current text is computed deterministically |

## The bottom line: the fair test

`python -m smartmoney.pipeline fair` re-scores all 23 directional ideas on the site (insiders, hedge funds, crowd, combined) the way a professional would:

* **Peer-group benchmark.** Each stock is compared with ~14 stocks of the same size, book-to-market and 12-1 month momentum (Daniel, Grinblatt, Titman & Wermers 1997), regrouped monthly from SEC XBRL shares and book equity, each used only from the day after it was filed. Random stock-months average −0.08% against their peers (t = −0.48), so the benchmark is unbiased.
* **One luck correction across all ideas** (Benjamini-Hochberg, false-discovery rate 5%), a 2019+ check, and costs: round-trip trading costs plus short-borrow fees for bearish ideas.
* **Result: no idea survives.** Only CEO/CFO selling looked significant against the S&P 500 (−0.78%, t = −2.26); against similar stocks it is −0.22% (t = −1.18). Executives sell after their stock has risen, so the gap reflects the kind of stock they sell. Three bullish ideas (first insider purchase in 2+ years, hedge-fund crowd buying, new high-conviction 13F positions) are positive against peers (t ≈ 2.3–2.5) but fail the luck correction (q = 0.18) and earn almost nothing after costs.
* **A correction made along the way.** Factor alphas were previously computed after costs on portfolios that *hold* the stocks. For bearish signals that counted trading costs in the signal's favour (about 2 of the 4.7 points of CEO/CFO "alpha"). Factor alpha is now estimated before costs. The earlier results below are kept for transparency and marked where the fair test overrides them.

## Phase 1 headline results (2012–2026, investable universe)

All figures are produced by `python -m smartmoney.pipeline insiders` and shown live in the UI. The UI text is generated from the result files, so it updates when the data does.

* **Insider purchases barely beat SPY.** The mean 60-trading-day excess return is about 0.1% (t ≈ 0.2). The median event lags the index.
* **They do time their own stock.** Against the *same stocks on random dates*, purchases outperform by about 1pp per 60 days. The placebo p-value is 0.005 for 8 of 9 buy signals.
* **That edge is not investable alpha.** Purchase portfolios load heavily on small caps. Net of costs, their Fama-French 5-factor + momentum alpha is ≤ 0 for every bullish signal except the 10% blockholder signal, which is positive but not significant.
* **Discretionary CEO/CFO sales looked like the strongest signal.** The 60-day excess vs the S&P 500 is −0.8% (t = −2.3), and factor alpha before costs is −2.4%/yr (t = −2.0). *Overridden by the fair test:* against similar stocks it is −0.2% (t = −1.2).
* **Look-ahead bias is real.** 79% of Form 4s from large issuers are accepted *after* the 4 pm close yet carry that day's filing date. A naive same-day entry books a spurious +1.2% day-one return.
* **Combining features overfits.** In-sample-fitted weights flip sign out-of-sample. The platform reports this instead of hiding it.

## Phases 2–5 headline results

* **Copying 13F filings does not work.** None of the 5 bullish 13F signals earns a significantly positive net factor alpha, and all 5 do worse than the same stocks on random dates. The median manager files 41 days after quarter end.
* **Hedge-fund group selling: mixed.** Stocks that 3 or more concentrated managers exit or cut have an FF5+momentum alpha before costs of −6.0%/yr (t = −2.8) in a daily portfolio, but event by event against similar stocks their 60-day return is −0.1% (t = −0.4). The fair test does not support it as a signal.
* **Crowd attention does not predict returns. Prices lead attention.** No Wikipedia-attention signal has significant alpha. In Granger tests, returns predict attention in 17% of stocks, versus 11% the other way (5% expected by chance).
* **Disagreement engine.** Holding all three groups' states fixed, insider buying has the strongest incremental association with later returns (+1.1% per 60 days, t = 2.1; out of sample t = 1.8). Insiders and institutions *agreeing* adds no edge.
* **Who moves first?** Insiders cluster-buy after steep declines (about −22% excess over the prior 60 days). Hedge-fund crowd buys happen in stocks that lagged during the quarter, and they drift up only after the 13F is public.

## Congress (STOCK Act) results

* **Copying members of Congress does not work.** 8,495 House trade reports (2014–2026; 6,024 electronic reports parsed, 2,471 scanned paper filings skipped and counted) give 42,346 stock trades. Any member purchase returns −0.28% over 60 trading days vs SPY (t = −0.89, n = 11,142); against similar stocks and after costs, no Congress signal survives the site-wide luck correction (best: large purchases ≥ $50,001, "weak: likely luck", q = 0.17).
* **Leadership, committee and cluster purchases add nothing**, and a member buy that follows a public insider buy is no stronger than one without (difference −0.13%, p = 0.78). Weighting by the disclosed amount (range midpoint) does not change any conclusion.
* **Timing.** Members buy after a ~1.3% run-up in the prior 20 trading days; the median trade is public 28 days later (17% after the 45-day deadline), and nothing happens after the filing.
* **Small, concentrated sample.** The top 5 traders account for 25% of purchase events. The Senate is not included: its disclosure site returns HTTP 403 to this environment.

## Reddit results

* **Coverage.** 192,247 ticker mentions of 4,082 stocks in r/wallstreetbets and r/stocks posts, 2012–2020 (Arctic Shift archive; posts only). The download was cut off at the project deadline: WallStreetBets is complete through December 2020, so the study stops there for both subreddits, and r/investing (one month downloaded) is left out rather than shrinking the window. 2021 onward, including the January 2021 GameStop episode, is not covered; rerunning `python -m smartmoney.pipeline reddit` resumes the download.
* **Mention spikes do not predict a direction you could trade on.** 247 spikes (≥ 8x the prior 60-day median, ≥ 10 posts from ≥ 5 authors) are followed by −1.3% over 5 days (a short reversal, t = −1.60) and +11% over 60 days vs SPY (t = 2.32; +8.3% vs similar stocks, t = 2.33). The 60-day drift is all 2019–2020 (+20%, 156 events) with nothing in 2012–2018 (−3.3%, t = −1.44), and the median is far smaller (+4.4%): it reflects the 2020 retail rally in a few small stocks, not a stable effect. Spikes are a no-direction control, so they are not counted as a tradeable signal.
* **Bullish and bearish Reddit spikes are too rare to test** (16 and 5 events).
* **Sentiment validation.** The sentiment model scores 0.65 macro-F1 (71% accuracy) on held-out, self-labelled Stocktwits posts. A direct Reddit-vs-Stocktwits comparison is not possible: the Stocktwits sample is 2026 and the Reddit data ends in 2020.

## Optional Bloomberg data

`python -m smartmoney.pipeline bloomberg` writes Excel workbooks (no Python Bloomberg API) generated from the project's data:
25 price workbooks covering 4,848 companies whose insider events have no free price history (±3 months around each event, total-return BDH plus SPY, Bloomberg IDs resolved from CUSIP or last ticker with a company-name check), and 50 news workbooks with daily story counts and news sentiment (optionally Twitter) for the 1,500 largest US stocks at each year-end. Refresh them on a Terminal, save into `data/bloomberg/prices/` or `data/bloomberg/news/`, and rerun the step. Bloomberg prices then replace the survivorship scenario guesses for those events, and news becomes the main crowd signal (Wikipedia remains the fallback). Switch with `SMARTMONEY_BLOOMBERG=auto|on|off`. Raw Bloomberg files are git-ignored; only computed results are committed.

## Methodology in one paragraph

Historical Form 3/4/5 data comes from the SEC's own structured datasets (2009Q1–2026Q3, 2.2M open-market trades). Filings too recent for the bulk datasets are parsed live from EDGAR XML. Each trade is classified: grants, exercises, tax withholding, gifts, 10b5-1 plans, DRIP/ESPP purchases and offering purchases are separated from discretionary open-market trades, and every exclusion gets a reason code. Events are keyed on the **filing date**. Entry is the **close of the next trading day**, and every window feature uses only filings dated on or before the event. CIK→ticker mappings are verified against the prices insiders reported paying, which rejects 409 reused or wrong tickers. Returns are dividend-adjusted and measured against SPY over identical dates. Inference uses month-clustered standard errors, cluster bootstrap confidence intervals, Holm correction, a 200-draw same-stock random-date placebo, and calendar-time portfolios with tiered transaction costs regressed on FF5 + momentum (Newey-West). The sample is split in-sample (2012–2018) and out-of-sample (2019+).

The full methodology, the quality funnel, survivorship accounting and the test report are on the **Methodology & Validation** page.

**Survivorship bounds.** About a third of insider buy events are in companies with no free price history, mostly ones that later vanished. Their final insider filings show how they left: 2,093 show a buyout closing (several insiders' holdings going to zero on one day) and 3,017 stopped filing without one. The detector is checked on Twitter, Activision and Celgene (buyouts), Bed Bath & Beyond and Sears (bankruptcies) and Apple (still listed). Events whose company vanished within ~90 days are added back as all bought out (+30%), all bust (−100%), or the evidence case (buyouts +30%, other exits −30%, per Shumway 1997). Every conclusion holds in the evidence case. No buy signal turns reliably profitable unless every vanished company was a buyout. The CEO/CFO selling warning is the most sensitive: it holds in the evidence case (t −1.97) but not if every exit was a buyout. Run it with `python -m smartmoney.pipeline survivorship`.

## Quick start

```bash
pip install -r requirements.txt
cp .env.example .env            # set SEC_USER_AGENT to your name + email (SEC fair-access policy)
python -m smartmoney.pipeline all       # SEC Form 4 + 13F (~5 GB raw), prices, Wikipedia, all research
python -m smartmoney.validate           # tests + live cross-checks against EDGAR
cd web && npm install && npm run build && cd ..
uvicorn smartmoney.api.app:app --port 8000   # open http://localhost:8000
```

For frontend development, run `npm run dev` in `web/`. It proxies `/api` to port 8000.

Pipeline steps can be run individually: `ingest`, `signals`, `reference`, `prices`, `insiders`, `congress`, `reddit`, `bloomberg`, `crowd`, `synthesis`, `fair`.

## Layout

```
smartmoney/
  sources/      SEC bulk Form 4 · Form 4 XML (live) · CIK/ticker reference · prices · Fama-French factors
  insiders/     classify.py (transaction quality, roles) · signals.py (point-in-time events, signal registry)
  research/     returns.py (timing convention) · stats.py · insider_study.py (event study, placebo, portfolios)
  api/          FastAPI: research results + per-ticker Radar
  validate.py   test suite + XML-vs-bulk re-parse + disclosure-timing study
web/            React + TypeScript + ECharts research terminal
data/results/   research outputs consumed by the UI (committed; raw/processed data are reproducible, not committed)
tests/          unit, look-ahead, known-answer (Dimon/JPM 2016, Berkshire/OXY 2022) tests
docs/DEVLOG.md  development log and decisions
```

## Data access in the build environment

Reddit's own API returns 403 and the Pushshift dumps are unreachable; Reddit posts come from the Arctic Shift archive (r/wallstreetbets and r/stocks through 2020; r/investing not finished; posts only, comments are ~30x more numerous). The archive allows about 2 requests a second, so the full history is a multi-day download. The Senate's eFD site returns 403, so Congress covers the House only. GDELT and Google Trends do not respond. Wikimedia throttles the shared IP (it now refuses every request with 429), and 79% of mapped companies' page views were fetched (2,463 of 3,108); the unfetched tail of Wikidata's arbitrary ordering is equal across exchanges, and `python -m smartmoney.pipeline wiki` resumes. Nothing is simulated in place of a missing source.

## Limitations

Free price data excludes most delisted companies. About 35% of insider buy events cannot be priced; this is measured and shown. 10b5-1 flags before 2023 rely on footnotes. Equal-weight daily rebalancing and tiered costs approximate real execution. Results describe 2012–2026 and are not investment advice.

## Data sources

SEC EDGAR (Insider Transactions Data Sets, submissions API, Form 4 XML, XBRL company facts) · Yahoo Finance daily prices · Kenneth R. French Data Library.
