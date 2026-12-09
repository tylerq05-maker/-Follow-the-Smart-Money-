import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { Json, fetchJson } from "../api";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Turn = { role: "user" | "assistant"; content: string };
type Sample = any;

const PAGES: Record<string, string> = {
  "": "Executive Overview", radar: "Smart Money Radar", insiders: "Insider Activity", institutions: "Institutional Holdings",
  crowd: "Crowd Attention", disagreement: "Disagreement Engine", "lead-lag": "Who Moves First?",
  scoreboard: "Performance Scoreboard", methodology: "Methodology & Validation",
};
const MODULES = ["insiders", "institutions", "crowd", "synthesis"] as const;
const SUGGESTIONS = [
  "Does copying insiders make money?",
  "Which signal has the strongest evidence?",
  "Explain the placebo test simply",
  "What is the crowd saying about GME?",
];

const r4 = (x: unknown) => (typeof x === "number" && Number.isFinite(x) ? Math.round(x * 1e4) / 1e4 : x ?? null);

/** Compact, number-exact views of the site's result files — the assistant's only source of facts. */
async function summary(mod: string): Promise<Json> { return fetchJson(`/api/${mod}/summary`); }

async function listSignals() {
  const rows: Json[] = await fetchJson("/api/synthesis/scoreboard");
  return rows.map((r) => ({ source: r.source, key: r.key, name: r.name, hypothesis: r.direction > 0 ? "bullish" : r.direction < 0 ? "bearish" : "no direction / control",
    n: r.n, mean_excess_60d: r4(r.mean_60), t_60d: r4(r.t_60), out_of_sample_mean_60d: r4(r.oos_mean_60), out_of_sample_t: r4(r.oos_t_60),
    vs_placebo: r4(r.placebo_diff), placebo_p: r4(r.placebo_p), ff6_alpha_per_year_net: r4(r.ff6_alpha), ff6_alpha_t: r4(r.ff6_t) }));
}

async function getSignal(key: string) {
  for (const mod of MODULES) {
    const s = await summary(mod).catch(() => null);
    const e = s?.event_study?.[key];
    if (!e) continue;
    const h = (smp: string) => Object.fromEntries(Object.entries(e[smp]).map(([k, v]: [string, Json]) => [`${k}d`, { n: v.n, mean: r4(v.mean), t: r4(v.t), median: r4(v.median), beat_spy: r4(v.hit_rate) }]));
    const p = s.portfolios?.[key];
    const pl = s.placebo?.[key];
    return { source: mod, meta: e.meta, holm_adjusted_p_60d: r4(e.p_holm_primary), skew_60d: e.skew,
      full_sample_by_horizon: h("full"), out_of_sample_by_horizon: h("out_of_sample"),
      placebo: pl ? { real_mean: r4(pl.real_mean), random_dates_mean: r4(pl.placebo_mean), difference: r4(pl.difference), p: r4(pl.p_empirical) } : null,
      portfolio: p ? { avg_holdings: r4(p.avg_holdings), net: p.full?.net, ff6_alpha: p.full?.ff6 ? { alpha_per_year: r4(p.full.ff6.alpha_ann), t: r4(p.full.ff6.alpha_t) } : null,
        ff6_out_of_sample: p.out_of_sample?.ff6 ? { alpha_per_year: r4(p.out_of_sample.ff6.alpha_ann), t: r4(p.out_of_sample.ff6.alpha_t) } : null } : null,
      by_year_mean_60d: e.by_year?.map((y: Json) => [y.year, r4(y.mean), y.n]) };
  }
  throw new Error(`No signal with key ${key}. Call list_signals for valid keys.`);
}

async function getFindings() {
  const [ins, inst, crowd, syn, sent, fair] = await Promise.all([...MODULES.map((m) => summary(m).catch(() => null)), fetchJson("/api/sentiment/summary").catch(() => null),
    fetchJson("/api/fair/summary").catch(() => null)]);
  return {
    fair_test: fair && { explanation: "Strictest test on the site (Scoreboard page): each stock vs ~similar stocks (size, value, momentum), false-discovery correction across all ideas, 2019+ check, net of trading and short-borrow costs.",
      ideas_tested: fair.config?.family_size, benchmark_bias_check_random_stocks: fair.random_check,
      signals: fair.signals.map((r: Json) => ({ source: r.source, signal: r.name, direction: r.direction, events: r.n_matched, vs_sp500_60d: r4(r.spy?.mean), vs_sp500_t: r4(r.spy?.t),
        vs_similar_stocks_60d: r4(r.peer?.mean), vs_similar_t: r4(r.peer?.t), from_2019_60d: r4(r.out_of_sample?.mean), from_2019_t: r4(r.out_of_sample?.t),
        after_costs_60d: r4(r.net?.mean), q_fdr: r4(r.q_bh), verdict: r.verdict })) },
    insiders: ins && { trades_parsed: ins.data_quality?.n_transactions, period: [ins.data_quality?.first_filing, ins.data_quality?.last_filing],
      lookahead_naive_day1_excess: r4(ins.lookahead?.naive_entry_mean_1d_excess), lookahead_proper_day1_excess: r4(ins.lookahead?.proper_entry_mean_1d_excess),
      buy_events: ins.coverage?.buy_events_total, buy_events_with_prices: ins.coverage?.buy_events_priced, ticker_mappings_rejected: ins.coverage?.symbol_status?.failed,
      survivorship_bounds: ins.survivorship && { unpriced_companies_by_exit: ins.survivorship.unpriced_issuers, assumptions: ins.survivorship.assumptions,
        signals: ins.survivorship.signals.map((r: Json) => ({ signal: r.name, observed_60d: r4(r.observed?.mean), observed_t: r4(r.observed?.t), unpriced_events: r.n_unpriced, exited_in_window: r.n_exit_in_window,
          all_bought_out: r.bought_out && { mean: r4(r.bought_out.mean), t: r4(r.bought_out.t), verdict: r.bought_out.verdict },
          all_bust: r.went_bust && { mean: r4(r.went_bust.mean), t: r4(r.went_bust.t), verdict: r.went_bust.verdict },
          evidence_case: r.evidence && { mean: r4(r.evidence.mean), t: r4(r.evidence.t), verdict: r.evidence.verdict },
          tipping_share_needed: r4(r.tipping?.share_needed), actual_exit_share: r4(r.actual_exit_share) })) },
      composite_score: ins.composite?.methods?.fitted_in_sample && { ic_in_sample: r4(ins.composite.methods.fitted_in_sample.in_sample?.spearman_ic), ic_out_of_sample: r4(ins.composite.methods.fitted_in_sample.out_of_sample?.spearman_ic) } },
    institutions: inst && { filings: inst.coverage?.n_filings, managers: inst.coverage?.n_managers, median_filing_lag_days: inst.coverage?.filing_lag_days?.median,
      berkshire_apple_last_quarters: inst.known_answers?.berkshire_aapl?.slice(-6) },
    crowd: crowd && { companies_with_pageviews: crowd.coverage?.tickers_downloaded, of_mapped: crowd.coverage?.wikidata_mappings, gamestop_2021: crowd.known_answers?.gme_2021 && { peak_day: crowd.known_answers.gme_2021.peak_day, ratio: r4(crowd.known_answers.gme_2021.ratio) },
      wallstreetbets: crowd.wsb && { peak_day: crowd.wsb.known_answer?.peak_day, peak_comments: crowd.wsb.known_answer?.peak_comments, granger_p: crowd.wsb.granger_p }, sources_status: crowd.sources_status },
    synthesis: syn && { horse_race_full: syn.horse_race?.full?.coefficients, horse_race_out_of_sample: syn.horse_race?.out_of_sample?.coefficients,
      granger_attention_vs_returns: syn.who_moves_first?.attention_returns?.granger, agreement_score_table: syn.tables?.agreement?.map((a: Json) => ({ score: a.score, n: a.n, mean_60d: r4(a.mean), t: r4(a.t) })) },
    sentiment_model: sent && { labelled_posts: sent.data?.labelled, test_posts: sent.data?.test,
      macro_f1: { majority: r4(sent.results?.all_test?.majority?.macro_f1), word_list: r4(sent.results?.all_test?.lexicon?.macro_f1), model: r4(sent.results?.all_test?.model?.macro_f1) },
      model_accuracy: r4(sent.results?.all_test?.model?.accuracy), model_auc: r4(sent.results?.all_test?.model?.auc) },
  };
}

async function getCompany(ticker: string) {
  const d: Json = await fetchJson(`/api/company/${encodeURIComponent(ticker.toUpperCase())}`);
  const i = d.insiders, n = d.institutions, c = d.crowd, st = d.voice?.stocktwits;
  return {
    overview: { name: d.overview?.name, ticker: d.overview?.ticker, sector: d.overview?.sector, market_cap: r4(d.overview?.market_cap),
      last_price: r4(d.price?.last_price), price_date: d.price?.last_date, returns: d.price?.returns },
    insiders: i?.available ? { windows: i.windows, recent_signals: i.signals?.slice(0, 8).map((s: Json) => ({ date: s.filing_date, signal: s.signal_name, value: r4(s.value), excess_after_60d: r4(s.exc_60) })) } : "not available",
    institutions: n?.available ? { quarter: n.period, holders: n.n_holders, total_value: r4(n.total_value), status_counts: n.status_counts,
      top_holders: n.top?.slice(0, 8).map((h: Json) => ({ manager: h.manager, status: h.status, value: r4(h.value) })) } : "not available",
    wikipedia_attention: c?.available ? { last_7d_vs_baseline: r4(c.ratio_7d), spike_days_2y: c.spikes?.length } : "not available",
    stocktwits: st?.available ? { posts: st.n_messages, author_tagged_bullish_share: r4(st.bullish_share), model_bullish_share: r4(st.model_bullish_share), window_utc: [st.from, st.to] } : "not available",
    headlines: d.voice?.headlines?.items?.slice(0, 5).map((h: Json) => `${h.title} (${h.source}, ${h.published})`) ?? [],
  };
}

const METHOD = `Fair test (strictest, Scoreboard page): each event is compared with an equal-weighted group of stocks with the same size, book-to-market value and 12-1 month momentum, regrouped monthly using only SEC filings already public (Daniel-Grinblatt-Titman-Wermers style); Benjamini-Hochberg false-discovery correction across every directional idea on the site; a 2019+ check; and net returns after round-trip trading costs plus, for bearish ideas, short-borrow fees. Factor alphas are estimated on returns before costs.
Timing: insider signals are dated at the SEC filing date and entered at the close of the NEXT trading day (79% of Form 4s are accepted after the 4pm close). 13F signals are dated at the manager's filing date or the 45-day deadline, never the quarter end. Wikipedia views for day d count as public on d+1.
Returns: buy-and-hold, dividend-adjusted, minus SPY over the same dates. Standard errors clustered by month; |t| >= 1.96 is the usual significance bar. Holm correction across signals.
Placebo: each event is replaced by random dates in the same stock (200 draws); 'vs placebo' is the real mean minus the random-date mean.
Portfolios: equal-weight, 60-trading-day holding, tiered trading costs, alpha versus Fama-French 5 factors + momentum (Newey-West t-stats).
Samples: in-sample 2012-2018, out-of-sample 2019-2026.
Limitations: about a third of insider buy events lack free price data (mostly delisted companies); Reddit ticker mentions, historical news (GDELT) and Google Trends were unreachable; Wikipedia coverage is about 79% of mapped companies; the sentiment model is validated on recent Stocktwits posts only and is not used in any backtest. Nothing here is investment advice.`;

function tools(onStep: (s: string) => void) {
  return [
    { name: "list_signals", description: "Lists every tested signal from all sources with its headline statistics (60-trading-day excess return vs SPY, t-stat, out-of-sample result, placebo difference and p, net Fama-French alpha). Use for comparisons and rankings.",
      execute: async () => { onStep("Reading the scoreboard…"); return listSignals(); } },
    { name: "get_signal", description: "Full statistics for ONE signal by key (from list_signals, e.g. BUY_CLUSTER, SELL_CEO_CFO, HF_CROWD_SELL, WIKI_SPIKE): definition, rationale, results by horizon, in/out-of-sample, placebo, portfolio alpha, yearly results.",
      inputSchema: { type: "object", properties: { key: { type: "string" } }, required: ["key"] },
      execute: async (a: Json) => { onStep(`Reading ${String(a.key)}…`); return getSignal(String(a.key)); } },
    { name: "get_key_findings", description: "The fair test (verdict per signal vs similar stocks, luck-corrected, after costs), dataset sizes, look-ahead diagnostic, survivorship bounds for delisted companies, known-answer checks (GameStop, Berkshire/Apple, WallStreetBets), the disagreement horse-race regression, lead-lag Granger results, data-source status and the sentiment model's validation scores.",
      execute: async () => { onStep("Reading key findings…"); return getFindings(); } },
    { name: "get_company", description: "Radar data for one ticker: price, insider activity and signals, 13F holders, Wikipedia attention, Stocktwits sentiment and headlines. Only a few saved companies are available; an error lists them.",
      inputSchema: { type: "object", properties: { ticker: { type: "string" } }, required: ["ticker"] },
      execute: async (a: Json) => { onStep(`Looking up ${String(a.ticker).toUpperCase()}…`); return getCompany(String(a.ticker)); } },
    { name: "get_methodology", description: "How results were produced: timing rules, return and statistics definitions, placebo, portfolios, samples and known limitations.",
      execute: async () => METHOD },
  ];
}

function rules(page: string) {
  return `You are the research assistant inside "Follow the Smart Money?", a website that tests whether copying corporate insiders, hedge funds (13F filings) or the online crowd beats the stock market (2012-2026). The viewer is on the "${page}" page.
Rules:
- Get facts ONLY from the tools. Every number you state must come from a tool result in this conversation; never estimate or recall numbers. If the data does not answer the question, say so plainly.
- Explain simply, for someone with no finance background, in short paragraphs or a few bullets (under 180 words unless asked for more). Define any jargon you must use.
- Be honest about uncertainty: say when a result is not statistically significant (|t| < 1.96) or rests on few events. Correlation is not causation.
- When useful, name the page of the site where the viewer can see it.
- Never give personal investment advice or tell anyone to buy or sell; you may describe what the research found.
- Plain text with simple "- " bullets and **bold** only; no tables or headings.`;
}

/** Minimal safe renderer: paragraphs, "- " bullets and **bold**. React escapes all text. */
function Rich({ text }: { text: string }) {
  const bold = (s: string, k: number) => s.split(/(\*\*[^*]+\*\*)/g).map((p, i) => (p.startsWith("**") && p.endsWith("**") ? <b key={`${k}-${i}`}>{p.slice(2, -2)}</b> : p));
  const blocks = text.split(/\n{2,}/);
  return <>{blocks.map((b, i) => {
    const lines = b.split("\n");
    if (lines.every((l) => /^\s*[-•*] /.test(l))) return <ul key={i}>{lines.map((l, j) => <li key={j}>{bold(l.replace(/^\s*[-•*] /, ""), j)}</li>)}</ul>;
    return <p key={i}>{lines.map((l, j) => <span key={j}>{bold(l, j)}{j < lines.length - 1 ? <br /> : null}</span>)}</p>;
  })}</>;
}

const ERR: Record<string, string> = {
  rate_limited: "Too many questions at once, or your Claude usage limit was reached. Try again in a little while.",
  session_expired: "Please sign in to Claude again, then ask again.",
  refused: "Claude declined that question. Try asking it differently.",
  empty_completion: "No answer came back. Try a simpler question.",
  prompt_too_large: "The conversation got too long. Start a new chat.",
  upstream_error: "The connection was interrupted. Ask again.",
};

export default function Assistant() {
  const loc = useLocation();
  const [sample, setSample] = useState<Sample | null>(null);
  const [canTools, setCanTools] = useState(false);
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [live, setLive] = useState<string | null>(null);
  const [step, setStep] = useState("");
  const [note, setNote] = useState("");
  const ctl = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    const c = (window as any).claude;
    if (!c?.use) return;
    c.use("sample").then(async (s: Sample) => {
      if (!alive || !s) return;
      const lim = await s.limits().catch(() => null);
      if (!alive) return;
      setCanTools(!!lim?.tools);
      setSample(() => s);
    }).catch(() => {});
    return () => { alive = false; };
  }, []);
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [turns, live, step]);

  if (!sample) return null;  // not available in this view: the feature stays hidden

  const page = PAGES[loc.pathname.split("/")[1] ?? ""] ?? "Executive Overview";
  const busy = live !== null;

  async function ask(q: string) {
    const question = q.trim();
    if (!question || busy) return;
    const history: Turn[] = [...turns, { role: "user" as const, content: question }].slice(-12);
    setTurns(history); setDraft(""); setNote(""); setLive(""); setStep("Thinking…");
    ctl.current = new AbortController();
    let input: Turn[];
    const opts: Json = { cache: false, signal: ctl.current.signal, onText: ({ text }: Json) => { setStep(""); setLive(text); } };
    if (canTools) {
      input = [{ role: "user", content: rules(page) }, ...history];
      opts.tools = tools(setStep);
    } else {
      // Older viewers without page tools: put the facts in the prompt instead.
      const facts = JSON.stringify({ signals: await listSignals().catch(() => []), findings: await getFindings().catch(() => ({})) });
      input = [{ role: "user", content: `${rules(page)}\nThe tools are unavailable here; use ONLY these facts:\n${facts.slice(0, 120000)}\n\nMethodology:\n${METHOD}` }, ...history];
    }
    try {
      const { text, truncated } = await sample(input, opts);
      setTurns([...history, { role: "assistant", content: text }]);
      if (truncated) setNote("The answer was cut short — ask for less at a time.");
    } catch (e: any) {
      const kept = e?.code === "refused" ? "" : (e?.text ?? "");
      if (kept) setTurns([...history, { role: "assistant", content: kept }]);
      if (["not_granted", "sampling_disabled", "not_declared", "capability_disabled", "capability_removed"].includes(e?.code)) { setSample(null); return; }
      if (e?.code !== "cancelled") setNote(ERR[e?.code] ?? ERR.upstream_error);
    } finally {
      setLive(null); setStep(""); ctl.current = null;
    }
  }

  return (
    <>
      {!open && <button className="ai-fab" onClick={() => setOpen(true)} aria-label="Ask the research assistant">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12Z" /></svg>Ask the research</button>}
      {open && <aside className="ai-panel" aria-label="Research assistant">
        <div className="ai-head">
          <div><div style={{ fontWeight: 650 }}>Research assistant</div><div className="dim" style={{ fontSize: 11.5 }}>Answers only from this site's results · uses your Claude account</div></div>
          <div style={{ display: "flex", gap: 6 }}>
            {turns.length > 0 && !busy && <button className="ai-ghost" onClick={() => { setTurns([]); setNote(""); }}>New chat</button>}
            <button className="ai-ghost" onClick={() => { ctl.current?.abort(); setOpen(false); }} aria-label="Close">✕</button>
          </div>
        </div>
        <div className="ai-body">
          {turns.length === 0 && !busy && <div className="ai-empty">
            <div className="muted" style={{ marginBottom: 10 }}>Ask anything about the findings, a signal, a company on the Radar, or how the tests work.</div>
            {SUGGESTIONS.map((s) => <button key={s} className="ai-chip" onClick={() => ask(s)}>{s}</button>)}
          </div>}
          {turns.map((t, i) => <div key={i} className={`ai-msg ${t.role}`}>{t.role === "assistant" ? <Rich text={t.content} /> : t.content}</div>)}
          {busy && <div className="ai-msg assistant">{live ? <Rich text={live} /> : <span className="dim">{step || "Thinking…"}</span>}
            {live && step ? <div className="dim" style={{ fontSize: 11.5, marginTop: 4 }}>{step}</div> : null}</div>}
          {note && <div className="ai-note">{note}</div>}
          <div ref={endRef} />
        </div>
        <form className="ai-form" onSubmit={(e) => { e.preventDefault(); ask(draft); }}>
          <textarea id="ai-input" value={draft} rows={2} placeholder="Ask a question…" onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(draft); } }} />
          {busy ? <button type="button" className="ai-send" onClick={() => ctl.current?.abort()}>Stop</button>
            : <button type="submit" className="ai-send" disabled={!draft.trim()}>Ask</button>}
        </form>
        <div className="dim" style={{ fontSize: 10.5, padding: "0 14px 10px" }}>AI can make mistakes; numbers come from the site's data. Not investment advice.</div>
      </aside>}
    </>
  );
}
