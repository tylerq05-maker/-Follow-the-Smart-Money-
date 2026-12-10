# Development log

Short record of what exists, key decisions and why, so later phases don't rediscover them.

## Phase 1 — Insiders (complete)

### Data
- **History:** SEC Insider Transactions Data Sets, 2009Q1–2026Q3. The SEC moved quarters from 2026 onward to
  `/files/datastandardsinnovation/...`, and the downloader tries both paths.
- **Live:** `data.sec.gov/submissions` + raw Form 4 XML. The submissions JSON is paginated; only `filings.recent` is used,
  which is enough because bulk data covers anything older.
- **`acceptanceDateTime` is genuine UTC.** A filing accepted at 22:47Z kept its same-day date, which is only possible
  before 10 pm ET. Section 16 filings accepted up to 10 pm ET keep that day's filing date.
- **Prices:** Yahoo chart API, stored as close (split-adjusted), adjclose (total return) and raw_close (splits undone),
  with bad-tick removal. Delisted symbols return 404, which creates survivorship bias (measured).
- **Ticker reuse is real.** Yahoo `FB` and `BBBY` are now other securities. The fix is CIK-keyed identity plus price
  reconciliation against reported trade prices, which rejects 409 mappings.
- **Not reachable from this environment:** Reddit API (403), Stooq. Wikimedia rate-limits this IP; Phase 3 needs a
  retry/backoff plan or another host. No `ANTHROPIC_API_KEY` is set, which Phase 3/6 needs.

### Decisions
- Research store = P/S trades only (2.2M rows). The Radar classifies an issuer's full history (all codes) on demand via DuckDB.
- Joint-filer de-duplication never merges distinct officers or directors. An earlier version did, and removed 124k rows instead of 85k.
- CEO/CFO is detected per title segment, with a check that a following segment isn't a division name.
- 10b5-1 = checkbox OR transaction footnote OR any plan language in the filing. This is conservative.
- Routine/opportunistic (Cohen, Malloy & Pomorski) uses FILING months of prior calendar years, so it is strictly point-in-time.
- Thresholds are fixed round numbers. The sensitivity grid is reported, not optimised.
- Arithmetic event means are inflated by right skew. The study reports median, mean excluding the top 1%, and log excess.

### Results snapshot
See the README. Key facts: buys have a same-stock edge but no net factor alpha; discretionary CEO/CFO sales are
significantly bearish out-of-sample; 10b5-1 sales show a small same-stock placebo gap (consistent with Jagolinzer 2009);
79% of large-issuer Form 4s are accepted after the close.

### Validation
42 pytest tests, including known answers (Dimon 500k JPM shares 2016-02-11; Berkshire OXY 2022), look-ahead tests and
a recomputation of cluster counts from raw filings. The XML re-parse matches the SEC bulk data field for field except
for cent rounding: the SEC bulk data rounds prices to cents.

### Runtimes (4 vCPU)
ingest 5 min · signals 1 min · prices 25 min · insiders study 8.5 min · validate 3 min.

## (Superseded plan) Phase 2 — 13F
- Use the SEC Form 13F data sets (structured, quarterly) and map CUSIP→CIK (needs a mapping source; investigate the
  SEC 13F securities list plus CUSIPs in filings).
- Signal date = 13F **filing** date. Never the quarter end.
- Known answer: Berkshire's reported AAPL position in the right quarter.
- Reuse research/returns.py, stats.py and the portfolio/placebo code in insider_study.py. Factor these into shared
  modules when the second source arrives.

## Phase 2 — Institutions (complete)
- SEC 13F data sets: 54 files, mixing quarterly and rolling 3-month filing windows; regrouped by PERIODOFREPORT. Newer files live under `/files/datastandardsinnovation/`.
- Values were reported in thousands before 2023-01-03 and in dollars after. This is verified: the implied AAPL price equals the close in both regimes (test).
- CUSIP→ticker: issuer-name match against the SEC ticker table, plus OpenFIGI (keyless, 25 requests/min, cached in data/cache/openfigi.json). A candidate is accepted only if value ÷ shares matches the market close at ≥ 70% of quarter ends. 7,864 CUSIPs were verified and about 1,000 candidates rejected.
- "Hedge-fund-like" = AUM ≥ $100M, 10–150 positions, top-10 ≥ 50%, ETF share < 20%. Without the ETF and position-floor conditions, 37% of managers qualified (ETF-heavy advisers and foundations); with them, 17%.
- Prior-quarter shares are split-adjusted. NVDA's 10:1 split is tested.
- Timing: manager signals use the manager's filing date; aggregate signals use the 45-day deadline (business-day rolled). Excluded: late originals, amendments, 583 filings with impossible periods, and 4 filed on their own quarter-end date (caught by a test).
- Gotchas: `both` is reserved in DuckDB; NaN tickers come from both OpenFIGI and the SEC table; the build needs about 6 GB of RAM (stop the API server first).

## Phase 3 — Crowd (Wikipedia attention; complete with caveats)
- Wikidata SPARQL maps NYSE/Nasdaq tickers to enwiki articles; ambiguous tickers are dropped. 3,108 links.
- Pageviews API: severe 429 throttling on the shared IP. Use one worker and patient backoff. 2,463 of 3,108 (79%) were fetched; by Dec 2026 Wikimedia answered every request with 429, so coverage stopped there (resumable).
- Views for day d are public on d+1. A spike is ≥ 3× the trailing 60-day median and ≥ 1,000 views. The unconditional spike signal has no assumed direction (two-sided test).
- Not reachable: Reddit (403), PullPush (refuses agents), Arctic Shift search (timeouts; its aggregate endpoint works), GDELT, Google Trends. Stocktwits works (recent messages only); its self-labelled Bullish/Bearish tags could validate sentiment in Phase 6.

## Phase 5 — Synthesis (complete)
- Panel: stock × 13F quarter dated at the deadline. Insider state uses filings in the prior 90 days; crowd state compares the last 30 days with the prior 182.
- Outputs: combination tables (cells with n < 30 flagged), a month-clustered horse-race regression, combo signals through the same engine, event-time profiles, attention↔return cross-correlation, and Granger tests (returns→attention 17%, attention→returns 11%).
- Bug caught: statsmodels removed `verbose=` from grangercausalitytests, and a bare except hid it, producing 0% shares. Now only degenerate-series errors are caught and the tested count is reported.

## Process lessons
- `pgrep`/`pkill -f` patterns are regexes: parentheses in `w.build(workers=1)` never matched, which left parallel fetchers running and let a waiter exit early. Match fixed substrings instead.
- Every narrative sentence in the UI is generated from result files; hard-coded claims were removed twice.

## Survivorship bounds (smartmoney/research/survivorship.py)
- Exit table from all Form 3/4/5 rows: last filing per issuer; inactive if no filing in the final 365 days of SEC data.
  Buyout signature: on one trans_date in the final 30 days, >= 3 insiders dispose common stock to zero via D/U and
  >= 75% of that day's D/U rows end at zero (rejects BBBY's $0 director forfeitures; requiring price > 0 missed real mergers).
- Unpriced events screened at filing vwap >= $3 (liquidity unknowable); BUY_DIP needs price history, so not assessable.
- Scenarios add back only events whose company exited within 90 calendar days; others treated as MAR; tipping point covers the rest.
- Result: all signals hold under the evidence case; SELL_CEO_CFO loses significance only if every exit was a buyout (tip 13.6% vs 5.4% actual exits).
- Merged into results/insiders/summary.json["survivorship"]; shown on Methodology; available to the assistant via get_key_findings.

## Fair test (fundamentals.py, benchmarks.py, fair_test.py)
- SEC XBRL companyfacts for 6,505 CIKs (cached per CIK in data/cache/facts): dei shares (classes summed per filing) + StockholdersEquity; usable from filed+1, max age 18 months.
- Monthly DGTW-style sequential 5x5x5 sort (size/BM/momentum 12-1), equal-weighted buy-and-hold groups (equal-weighted because event means are equal-weighted); 25-group size x momentum fallback without book equity. ~1,900 stocks/month, ~14 per group.
- Benchmark bias check: 20k random stock-months average -0.08% (t -0.48) vs peers.
- BH + Holm across all 23 directional signals; verdict needs direction, q<0.05, 2019+ sign, net>0. Borrow fees 0.5/2/6%/yr by liquidity tier.
- Result: 0 survive. SELL_CEO_CFO -0.78% vs SPY -> -0.22% vs peers.
- Bug fixed: FF6 alpha was estimated on NET returns of long portfolios, flattering bearish signals by the cost drag; now ff6_gross (ff6 kept for buys' after-cost view).
- Bug fixed in fair_test verdicts: stale loop variable `c` used for the small-sample check.

## Congress, Bloomberg templates, per-ticker Reddit (2026-12)

* **Congress** (`sources/congress.py`, `research/congress_study.py`, pipeline step `congress`). House Clerk yearly index → FilingType P; DocID "2…" = electronic text PDF (parsed with `pdftotext -raw`), 8/9… = scanned (skipped, counted). Parser splits records on status lines ("FILING STATUS"/"F S :"), drops repeated page headers and annotation lines, and is case-insensitive (font glitches like "gOOgl", "[sT]", "s"). Cache = extracted text per PTR under data/raw/congress/house/ptr (PDFs discarded). Ticker → CIK is point-in-time from Form 4 symbol usage, preferring the filer whose name matches the asset text; a ticker later reused by another company is re-priced to the original company's own symbol (IR Feb 2020 → TT) or excluded (TICKER_REUSED). Leadership from congress-legislators YAML; committees from Stewart (MIT) through Jan 2019 + Clerk MemberData (119th); 2019-01-03..2025-01-03 has no free roster (committee test covers ~50% of buys). Senate eFD: 403 after accepting terms → reported unavailable, not retried.
* Portfolios accept an optional `wt` column (midpoint-weighted books); equal-weight path unchanged.
* **Bloomberg** (`sources/bloomberg_prices.py`, `bloomberg_news.py`, step `bloomberg`, switch `SMARTMONEY_BLOOMBERG`). Templates: Instructions / Tickers (BDP ID_BB_GLOBAL + NAME) / Data (one BDH block per issuer-window, 4 columns) / SPY. Loader rejects unresolved IDs and name mismatches, writes `BBG-<cik>` price files, and `mask_windows` voids horizons past a window edge unless the security stopped trading inside it (a real delisting). Tested on hand-made workbooks (tests/test_bloomberg.py).
* **Reddit** (`sources/reddit.py`): Arctic Shift `/api/posts/search`, 100 posts/request, 2 req/s, cached per subreddit-month (~3.2M posts, several hours). Mention rules: $cashtag always; CAPS word of 2–5 letters; common-word / ≤2-letter tickers need a cashtag or the company-name stem in the same post; posts with >10 tickers ignored; one author-ticker-day counts once. Sentiment = existing Stocktwits-trained model on single-ticker posts; validation = its Stocktwits held-out score plus a per-ticker Reddit-vs-Stocktwits agreement check.
* **Reddit cut-off (2026-12-10).** Download stopped at the deadline: WSB complete to 2020-12 (Jan 2021 27/31 days cached), stocks to 2021-01, investing 2012-01 only. `coverage()` now drops subreddits with < MIN_MONTHS=24 months (reported as `excluded`) and the window is the min of the rest → 2012-01..2020-12. 192k mentions, 4,082 tickers, 626 spike days, 247 priced spike events. REDDIT_SPIKE: 5d −1.3% (t −1.6), 60d +11% vs SPY (t 2.3), +8.3% vs peers (t 2.3) but all 2019–20 (IS 2012–18 −3.3%); control signal, no verdict. BULL 16 / BEAR 5 events: too few. Reddit-vs-Stocktwits agreement check reports "no overlap" (Stocktwits 2026, Reddit ≤ 2020) instead of crashing. Resume: `python -m smartmoney.pipeline reddit`.
