import { useMemo, useState } from "react";
import { Json, useApi } from "../api";
import Chart, { C, axis } from "../components/Chart";
import { Card, ErrorBox, Loading, PageHead, Section, Seg, Stat } from "../components/ui";
import { int, isNum, num, pct } from "../format";
import { CurveChart, Grid, Heatmap, PathChart, PlaceboChart, PortfolioCard, Robust, Scoreboard, SkewCard, YearChart, dirLabel } from "./Insiders";

type Sample = "full" | "in_sample" | "out_of_sample";
const SAMPLES: { v: Sample; l: string }[] = [{ v: "full", l: "Full" }, { v: "in_sample", l: "In-sample ≤2018" }, { v: "out_of_sample", l: "Out-of-sample 2019+" }];

export default function Crowd() {
  const s = useApi("/api/crowd/summary");
  const paths = useApi("/api/crowd/paths");
  const curves = useApi("/api/crowd/curves");
  const [sel, setSel] = useState("WIKI_SPIKE");
  const [sample, setSample] = useState<Sample>("full");
  const head = <PageHead kicker="Phase 3 · The crowd · Wikipedia attention" title="Does crowd attention predict returns?" />;
  if (s.error) return <>{head}<ErrorBox error={s.error} /></>;
  if (!s.data) return <>{head}<Loading h={500} /></>;
  const d: Json = s.data;
  const keys: string[] = d.signals.map((x: Json) => x.key).filter((k: string) => d.event_study[k]);
  const es = d.event_study[sel] ?? d.event_study[keys[0]];
  const cov = d.coverage;
  return (
    <div className="fade">
      <PageHead kicker="Phase 3 · The crowd · Wikipedia attention" title="Does crowd attention predict returns?"
        sub={`Main attention signal: ${d.main_crowd_signal === "bloomberg_news" ? "Bloomberg daily news story counts (Wikipedia is the fallback)" : "daily English-Wikipedia page views for every NYSE/Nasdaq company with an article, 2016 onward (Bloomberg news replaces it automatically when its workbooks are loaded)"}; per-ticker Reddit mentions alongside. Attention is not sentiment: a spike says people are looking, not that they are buying, so generic spike signals have no assumed direction and are tested two-sided.`}
        right={<Seg value={sample} options={SAMPLES} onChange={setSample} />} />
      <div className="grid g4">
        <Stat label="Companies with page views" value={int(cov.tickers_downloaded)} foot={`of ${int(cov.wikidata_mappings)} Wikidata links · ${int(cov.tickers_with_events)} ever cross a threshold`} />
        <Stat label="Attention-spike days" value={int(cov.spike_days)} foot={`≥ ${d.config.spike_ratio}x the ${d.config.baseline_days}-day median, ≥ ${int(d.config.spike_min_views)} views`} />
        <Stat label="GameStop peak (known answer)" value={d.known_answers.gme_2021 ? `${num(d.known_answers.gme_2021.ratio, 0)}x` : "—"} foot={d.known_answers.gme_2021 ? `${int(d.known_answers.gme_2021.peak_views)} views on ${d.known_answers.gme_2021.peak_day}` : ""} />
        <Stat label="Timing" value="d + 1" foot="views for a UTC day count as public the next day" />
      </div>

      <Section title="Data-source status (no source is simulated)">
        <Card>
          <table className="t"><tbody>{Object.entries(d.sources_status).map(([k, v]) => (
            <tr key={k}><td style={{ fontWeight: 600, width: 160 }}>{k.replace("_", " ")}</td>
              <td><span className={`pill ${String(v).startsWith("live") ? "pos" : /^(reachable|partial)/.test(String(v)) ? "warn" : "neg"}`}>{String(v).split(":")[0]}</span></td>
              <td className="muted" style={{ whiteSpace: "normal" }}>{String(v).split(":").slice(1).join(":")}</td></tr>))}</tbody></table>
        </Card>
      </Section>

      <Section title="Known answer · GameStop, January 2021"><GmeChart k={d.known_answers.gme_2021} /></Section>
      {d.reddit && d.reddit.status !== "not built" && <RedditSection r={d.reddit} />}
      {d.wsb && <WsbSection w={d.wsb} />}
      <SentimentSection />

      <Section title="Signal scoreboard · 60-trading-day excess return vs SPY">
        <Card desc="Control-style (no-direction) signals are coloured by sign only; their p-values are two-sided.">
          <Scoreboard d={d} keys={keys} sel={sel} setSel={setSel} sample={sample} />
        </Card>
      </Section>
      <Section title="Excess return by horizon"><Card><Heatmap d={d} keys={keys} sample={sample} /></Card></Section>
      <Section title={`Signal detail · ${es.meta.name}`}>
        <div className="grid g3" style={{ marginBottom: 14 }}>
          <Card title="Definition" right={dirLabel(es.meta.direction)} className="span2">
            <div style={{ color: "var(--text)" }}>{es.meta.definition}</div><div className="muted" style={{ marginTop: 6 }}>{es.meta.rationale}</div>
            <div className="dim" style={{ marginTop: 8, fontSize: 11.5 }}>{int(es.meta.n_events)} events · {int(es.meta.n_issuers)} companies · {es.meta.first} → {es.meta.last}</div>
          </Card>
          <SkewCard es={es} />
        </div>
        <div className="grid g2">
          <Card title="Cumulative excess return after the attention shock">{paths.data ? <PathChart rows={paths.data[sel]} dir={es.meta.direction} /> : <Loading />}</Card>
          <Card title="Placebo · same stocks, random dates"><PlaceboChart p={d.placebo[sel]} /></Card>
          <Card title="Calendar-time portfolio (net of costs)">{curves.data ? <CurveChart c={curves.data[sel]} /> : <Loading />}</Card>
          <PortfolioCard p={d.portfolios[sel]} sample={sample} />
          <Card title="Stability by year"><YearChart rows={es.by_year} /></Card>
          <Card title="Robustness"><Robust es={es} /></Card>
        </div>
      </Section>
      <Section title="Spike-size sensitivity"><Card><Grid rows={d.robustness_grid} /></Card></Section>
    </div>
  );
}

function GmeChart({ k }: { k: Json }) {
  const option = useMemo(() => !k ? {} : ({
    legend: { top: 0, right: 0, textStyle: { color: C.text } }, grid: { left: 64, right: 16, top: 30, bottom: 30 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: k.series.map((r: Json) => r.date), ...axis({ splitLine: { show: false } }) },
    yAxis: { type: "log", ...axis() },
    series: [
      { name: "Daily views", type: "line", data: k.series.map((r: Json) => r.views), symbol: "none", lineStyle: { color: C.gold, width: 2 } },
      { name: "60-day median baseline", type: "line", data: k.series.map((r: Json) => r.baseline), symbol: "none", lineStyle: { color: C.gray, type: "dashed" } },
    ],
  }), [k]);
  if (!k) return <div className="empty">GameStop page views not available.</div>;
  return <Card desc={`Peak ${int(k.peak_views)} views on ${k.peak_day} — ${pct(k.ratio - 1, 0)} above the trailing baseline (log scale). The system must flag this; tests/test_crowd.py asserts it.`}><Chart option={option} height={260} /></Card>;
}

function WsbSection({ w }: { w: Json }) {
  const series = useMemo(() => ({
    grid: { left: 80, right: 16, top: 20, bottom: 50 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => int(v) },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 16, bottom: 6, borderColor: C.line }],
    xAxis: { type: "category", data: w.series.dates, ...axis({ splitLine: { show: false } }) },
    yAxis: { type: "log", ...axis() },
    series: [{ name: "Comments per day (weekly average)", type: "line", data: w.series.comments.map((v: number) => Math.max(v, 1)), symbol: "none",
      lineStyle: { color: C.neg, width: 1.4 }, areaStyle: { color: "rgba(224,93,93,.08)" } }],
  }), [w]);
  const xc = useMemo(() => ({
    grid: { left: 60, right: 16, top: 20, bottom: 36 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
    xAxis: { type: "category", data: w.lags, name: "lag k (trading days)", nameLocation: "middle", nameGap: 22, nameTextStyle: { color: C.dim }, ...axis({ splitLine: { show: false } }) },
    yAxis: { type: "value", min: -0.06, max: 0.06, ...axis({ axisLabel: { color: C.dim, formatter: (v: number) => num(v, 2) } }) },
    series: [{ type: "bar", data: w.xcorr.map((v: number, i: number) => ({ value: v, itemStyle: { color: w.lags[i] < 0 ? C.blue : w.lags[i] === 0 ? C.gold : C.violet } })) }],
  }), [w]);
  const g = w.granger_p;
  return (
    <Section title="Market context · r/wallstreetbets activity (whole subreddit)">
      <div className="grid g3">
        <Card title="Comments per day on r/wallstreetbets" className="span2"
          desc={`${w.first} → ${w.last}, from the Arctic Shift Reddit archive (weekly average, log scale). Peak: ${int(w.known_answer.peak_comments)} comments on ${w.known_answer.peak_day}, ${num(w.known_answer.ratio, 0)}x the 60-day median — the same day GameStop's Wikipedia views peaked.`}>
          <Chart option={series} height={260} />
        </Card>
        <Card title="Does retail frenzy move small caps?" desc="Daily abnormal WSB activity (vs. its 60-day median, public the next day) against small-cap minus large-cap returns (IWM − SPY).">
          <Chart option={xc} height={170} />
          <div className="kv" style={{ marginTop: 8 }}>
            <dt>Activity → returns (Granger p)</dt><dd>{num(g.activity_to_smallcap_returns, 2)}</dd>
            <dt>Returns → activity (Granger p)</dt><dd>{num(g.smallcap_returns_to_activity, 2)}</dd>
            <dt>Days with activity ≥ 3x normal</dt><dd>{int(w.spike_days)}</dd>
          </div>
          <div className="dim" style={{ marginTop: 8, fontSize: 11.5 }}>{(g.activity_to_smallcap_returns ?? 1) > 0.05 ? "No predictive link in either direction at the 5% level. " : ""}{w.note}</div>
        </Card>
      </div>
    </Section>
  );
}

/** Validation of the crowd-sentiment model against author-labelled Stocktwits posts. */
function SentimentSection() {
  const r = useApi("/api/sentiment/summary");
  const [sub, setSub] = useState<"all_test" | "unseen_authors">("all_test");
  const S: Json = r.data;
  const tr = useMemo(() => !S?.transfer?.points?.length ? {} : ({
    grid: { left: 56, right: 16, top: 34, bottom: 40 },
    tooltip: { trigger: "item", formatter: (p: Json) => `${p.data[2]}: tagged ${pct(p.data[0], 0, false)} · model on untagged ${pct(p.data[1], 0, false)}` },
    xAxis: { type: "value", name: "bullish share of TAGGED posts", nameLocation: "middle", nameGap: 26, nameTextStyle: { color: C.dim }, min: 0, max: 1, ...axis({ axisLabel: { color: C.dim, formatter: (v: number) => pct(v, 0, false) } }) },
    yAxis: { type: "value", name: "model, untagged posts", nameTextStyle: { color: C.dim }, min: 0, max: 1, ...axis({ axisLabel: { color: C.dim, formatter: (v: number) => pct(v, 0, false) } }) },
    series: [{ type: "scatter", symbolSize: 9, itemStyle: { color: C.gold, opacity: 0.85 },
      data: S.transfer.points.map((p: Json) => [p.tagged_share, p.model_on_untagged, p.symbol]),
      markLine: { silent: true, symbol: "none", lineStyle: { color: C.gray, type: "dashed" }, data: [[{ coord: [0, 0] }, { coord: [1, 1] }]] } }],
  }), [S]);
  if (r.error) return null;
  if (!S) return <Section title="Crowd sentiment model"><Loading h={200} /></Section>;
  const R = S.results[sub];
  const rows: [string, Json][] = [["Always say 'Bullish'", R.majority], ["Word list (finance + retail slang)", R.lexicon], ["Trained model", R.model]];
  const cm = R.model.confusion.matrix;
  return (
    <Section title="Crowd sentiment model · validated against author-labelled posts">
      <div className="callout" style={{ marginBottom: 14 }}>
        <b>How it was tested.</b> {int(S.data.messages_collected)} recent Stocktwits posts on {S.data.symbols} tickers; {int(S.data.labelled)} were tagged Bullish or Bearish by their own authors. The model was trained on the older {int(S.data.train)} and scored on the newest {int(S.data.test)} ({S.data.test_period[0]} → {S.data.test_period[1]} UTC), with ticker symbols hidden so it reads language, not popularity. {int(S.data.quality_filter.duplicates)} duplicate posts and {S.data.quality_filter.bot_accounts} bot-like accounts were removed first.
      </div>
      <div className="grid g3">
        <Card title="Accuracy on unseen posts" className="span2" right={<Seg value={sub} onChange={setSub} options={[{ v: "all_test", l: "All test posts" }, { v: "unseen_authors", l: `New authors only (${int(S.data.test_unseen_authors)})` }]} />}>
          <table className="t"><thead><tr><th>Method</th><th className="r">Accuracy</th><th className="r">Balanced acc.</th><th className="r">Macro F1</th>
            <th className="r">Bullish P / R</th><th className="r">Bearish P / R</th><th className="r">AUC</th></tr></thead>
            <tbody>{rows.map(([n, m]) => <tr key={n} style={n === "Trained model" ? { fontWeight: 600 } : {}}><td>{n}</td>
              <td className="r num">{pct(m.accuracy, 1, false)}</td><td className="r num">{pct(m.balanced_accuracy, 1, false)}</td><td className="r num">{num(m.macro_f1, 3)}</td>
              <td className="r num">{pct(m.bullish.precision, 0, false)} / {pct(m.bullish.recall, 0, false)}</td>
              <td className="r num">{pct(m.bearish.precision, 0, false)} / {pct(m.bearish.recall, 0, false)}</td>
              <td className="r num">{m.auc ? num(m.auc, 3) : "—"}</td></tr>)}</tbody></table>
          <div className="dim" style={{ fontSize: 11.5, marginTop: 8 }}>P = precision (when it says Bullish, how often right), R = recall (how many Bullish posts it finds). {pct(S.data.bullish_share, 0, false)} of labelled posts are Bullish, so accuracy alone flatters always-bullish guessing; macro F1 and balanced accuracy weigh both classes equally.</div>
        </Card>
        <Card title="Trained model · confusion matrix" desc={`${int(R.model.n)} test posts`}>
          <table className="t" style={{ tableLayout: "fixed" }}><thead><tr><th>Author said ↓ · model said →</th><th className="r">Bullish</th><th className="r">Bearish</th></tr></thead>
            <tbody>{["Bullish", "Bearish"].map((l, i) => <tr key={l}><td style={{ fontWeight: 600 }}>{l}</td>
              {cm[i].map((v: number, j: number) => <td key={j} className={`r num ${i === j ? "pos" : "neg"}`}>{int(v)}</td>)}</tr>)}</tbody></table>
          <div className="kv" style={{ marginTop: 12 }}><dt>Regularisation (chosen by CV on training data)</dt><dd>C = {S.chosen_C}</dd>
            <dt>Word list finds a sentiment word in</dt><dd>{pct(S.lexicon_coverage, 0, false)} of posts</dd></div>
        </Card>
        <Card title="Words the model leans on">
          <div className="grid g2" style={{ gap: 10 }}>
            <div>{S.top_bullish_terms.slice(0, 12).map((t: Json) => <div key={t.term} className="pos mono" style={{ fontSize: 12 }}>{t.term}</div>)}</div>
            <div>{S.top_bearish_terms.slice(0, 12).map((t: Json) => <div key={t.term} className="neg mono" style={{ fontSize: 12 }}>{t.term}</div>)}</div>
          </div>
        </Card>
        <Card title="Does it work on posts nobody tagged?" className="span2" desc={`Per ticker: bullish share among tagged posts vs. the model's average reading of untagged posts in the same period (${S.transfer.n_symbols} tickers${S.transfer.correlation != null ? `, correlation ${num(S.transfer.correlation, 2)}` : ""}).`}>
          {S.transfer.points?.length ? <Chart option={tr} height={240} /> : <div className="empty">Too few tickers with both tagged and untagged posts.</div>}
          {isNum(S.transfer.correlation) && <div className="dim" style={{ fontSize: 11.5, marginTop: 6 }}>{S.transfer.correlation < 0.5
            ? "Weak agreement: the model's per-ticker readings bunch together, so it is better at judging single posts than at ranking tickers by mood. Ticker-level readings on the Radar should be treated as rough."
            : "The model's per-ticker readings track the authors' own tags reasonably well."}</div>}
        </Card>
        <Card title="Where it goes wrong" className="span3" desc="The model's most confident mistakes on test posts — sarcasm, questions and context it cannot see.">
          {S.errors.map((e: Json, i: number) => <div key={i} style={{ padding: "7px 0", borderBottom: "1px solid var(--line)", fontSize: 12.5 }}>
            <span className={`pill ${e.label === "Bullish" ? "pos" : "neg"}`} style={{ marginRight: 8 }}>author: {e.label}</span>
            <span className="dim mono" style={{ marginRight: 8 }}>model {pct(e.model_bullish_prob, 0, false)} bullish</span><span className="muted">{e.text}</span></div>)}
          <div className="dim" style={{ fontSize: 11.5, marginTop: 10 }}>{S.limitations.join(" ")}</div>
        </Card>
      </div>
    </Section>
  );
}


function RedditSection({ r }: { r: Json }) {
  const g = r.gme_2021;
  const option = useMemo(() => g ? ({
    grid: { left: 54, right: 16, top: 20, bottom: 30 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: g.series.map((x: Json) => x.date), ...axis({ splitLine: { show: false } }) },
    yAxis: { type: "value", ...axis() },
    series: [{ type: "bar", data: g.series.map((x: Json) => x.mentions), itemStyle: { color: C.violet } }],
  }) : null, [g]);
  const v = r.validation_stocktwits, a = r.validation_agreement ?? {};
  return (
    <Section title="Reddit · per-ticker mentions and sentiment">
      <div className="grid g3">
        <Card title="GameStop posts per day (known answer)" className="span2"
          desc={g ? `Posts mentioning GME across r/wallstreetbets, r/stocks and r/investing. Peak ${int(g.peak_mentions)} on ${g.peak_day}, ${num(g.ratio, 0)}x its 60-day median.` : "GME not found in the cached months."}>
          {option ? <Chart option={option} height={240} /> : <div className="empty">No data.</div>}
        </Card>
        <Card title="Coverage and rules" desc={`${r.first} → ${r.last} · ${int(r.tickers)} tickers · ${int(r.mentions)} ticker-posts · ${int(r.spike_days)} spike days`}>
          <div className="muted" style={{ fontSize: 12.5 }}>{r.rules}</div>
          <div className="dim" style={{ marginTop: 8, fontSize: 12 }}>Matched as: {Object.entries(r.by_rule as Record<string, number>).map(([k, n]) => `${k} ${int(n)}`).join(" · ")}</div>
        </Card>
        <Card title="Sentiment validation" desc="The post classifier is graded on Stocktwits posts whose authors tagged them Bullish or Bearish (held-out test set).">
          {v ? <div className="kv"><dt>Accuracy</dt><dd>{pct(v.accuracy, 1, false)}</dd><dt>Balanced accuracy</dt><dd>{pct(v.balanced_accuracy, 1, false)}</dd><dt>Macro F1</dt><dd>{num(v.macro_f1, 2)}</dd><dt>Test posts</dt><dd>{int(v.n)}</dd></div> : <div className="empty">Not built.</div>}
          <div className="dim" style={{ marginTop: 8, fontSize: 12 }}>{a.spearman != null ? `Reddit vs Stocktwits bullishness, same tickers and weeks: Spearman ${num(a.spearman, 2)} across ${int(a.tickers)} tickers (p ${num(a.p, 3)}). ` : a.note ? `${a.note}. ` : ""}{r.validation_note}</div>
        </Card>
      </div>
    </Section>
  );
}
