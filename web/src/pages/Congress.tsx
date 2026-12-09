import { useMemo, useState } from "react";
import { Json, useApi } from "../api";
import Chart, { C, axis } from "../components/Chart";
import { Card, ErrorBox, Loading, PageHead, Section, Seg, Stat } from "../components/ui";
import { int, num, pct } from "../format";
import { CurveChart, Grid, Heatmap, PathChart, PlaceboChart, PortfolioCard, Robust, Scoreboard, SkewCard, YearChart, dirLabel } from "./Insiders";

type Sample = "full" | "in_sample" | "out_of_sample";
const SAMPLES: { v: Sample; l: string }[] = [{ v: "full", l: "Full" }, { v: "in_sample", l: "In-sample ≤2018" }, { v: "out_of_sample", l: "Out-of-sample 2019+" }];
const KICK = "Congress · STOCK Act Periodic Transaction Reports";
const REASONS: Record<string, string> = {
  BOND: "Bonds and Treasuries", UNMAPPED_TICKER: "Ticker not matched to a listed US company (ADRs, OTC, ETFs without a code)",
  NON_EQUITY_ASSET: "Other assets (private funds, crypto, real estate…)", OPTION: "Options", NO_TICKER: "No ticker given",
  FUND_ETF: "Funds and ETFs", EXCHANGE: "Exchanges (not a buy or sell decision)", BAD_DATE: "Trade dated after the filing, or >3 years before",
  TICKER_REUSED: "Ticker later reused by another company, no price history for the original",
};

export default function Congress() {
  const s = useApi("/api/congress/summary");
  const paths = useApi("/api/congress/paths");
  const curves = useApi("/api/congress/curves");
  const [sel, setSel] = useState("CONG_BUY");
  const [sample, setSample] = useState<Sample>("full");
  if (s.error) return <><PageHead kicker={KICK} title="Congress" /><ErrorBox error={s.error} /></>;
  if (!s.data) return <><PageHead kicker={KICK} title="Congress" /><Loading h={500} /></>;
  const d: Json = s.data;
  const keys: string[] = d.signals.map((x: Json) => x.key).filter((k: string) => d.event_study[k]);
  const es = d.event_study[sel] ?? d.event_study[keys[0]];
  const D = d.data, F = D.filings, Cn = D.concentration, lag = D.lag;
  const years = F.by_year.filter((y: Json) => y.included_trades > 0).map((y: Json) => y.year);
  const buy = d.event_study.CONG_BUY?.full?.["60"] ?? {};
  const sig = keys.filter((k) => (d.event_study[k].p_holm_primary ?? 1) < 0.05);

  return (
    <div className="fade">
      <PageHead kicker={KICK} title="Do members of Congress trade on information?"
        sub={<>Every electronically filed House trade report, {years[0]}–{years[years.length - 1]}. A trade becomes public on its <b>filing date</b> (members have up to 45 days); every signal is dated there and bought at the next day's close, never on the trade date.</>}
        right={<Seg value={sample} options={SAMPLES} onChange={setSample} />} />

      <div className="grid g5">
        <Stat label="House trade reports" value={int(F.ptrs)} foot={`${int(F.electronic)} parsed · ${int(F.scanned_skipped)} scanned paper filings skipped`} />
        <Stat label="Stock trades used" value={int(D.rows.included)} foot={`of ${int(D.rows.parsed)} disclosed lines`} />
        <Stat label="Median reporting lag" value={`${num(lag.median, 0)} days`} foot={`${pct(lag.share_over_45d, 0, false)} filed after 45 days`} />
        <Stat label="Top 5 traders' share" value={pct(Cn.top5_share_of_buy_events, 0, false)} foot={`of buy events · ≈${num(Cn.effective_members, 0)} "effective" members`} />
        <Stat label="Any member buy, 60d vs SPY" value={pct(buy.mean, 2)} cls={buy.mean >= 0 ? "pos" : "neg"} foot={`t = ${num(buy.t, 2)} · n = ${int(buy.n)}`} />
      </div>

      <div className="callout" style={{ marginTop: 14 }}>
        <b>Read this sample with care.</b> It is small by market standards and concentrated: {Cn.top_traders.slice(0, 3).map((t: Json) => `${t.member} (${pct(t.share, 0, false)})`).join(", ")} alone account for {pct(Cn.top_traders.slice(0, 3).reduce((a: number, t: Json) => a + t.share, 0), 0, false)} of purchase events, so a "Congress" result is largely a result about a handful of portfolios.
        {" "}Amounts are disclosed only as ranges, so each event is weighted equally and, separately, by its range midpoint. The Senate is not included: {d.sources_status.senate.replace(/^unavailable: /, "")}.
        {" "}{sig.length ? `${sig.length} signal(s) pass the Holm correction.` : "No signal passes the Holm correction for testing several ideas."}
      </div>

      <Section title="Signal scoreboard · 60-trading-day excess return vs SPY">
        <Card desc="Click a row to inspect. Month-clustered t-stats; placebo = same stocks on random dates; FF6 α = calendar-time portfolio alpha vs Fama-French 5 factors + momentum.">
          <Scoreboard d={d} keys={keys} sel={sel} setSel={setSel} sample={sample} />
        </Card>
      </Section>

      <Section title="Excess return by horizon">
        <Card desc="Mean excess return / clustered t-stat. Green = hypothesis held in the direction predicted.">
          <Heatmap d={d} keys={keys} sample={sample} />
        </Card>
      </Section>

      <Section title="One event, one vote · or weight by the disclosed amount?">
        <Card desc="Each disclosed range is replaced by its midpoint ($1,001–$15,000 → $8,000). Weighted results lean on the few largest trades; the last column shows how much.">
          <WeightTable d={d} keys={keys} sample={sample} />
        </Card>
      </Section>

      <Section title={`Signal detail · ${es.meta.name}`}>
        <div className="grid g3" style={{ marginBottom: 14 }}>
          <Card title="Definition" right={dirLabel(es.meta.direction)} className="span2">
            <div style={{ color: "var(--text)" }}>{es.meta.definition}</div>
            <div className="muted" style={{ marginTop: 6 }}>{es.meta.rationale}</div>
            <div className="dim" style={{ marginTop: 8, fontSize: 11.5 }}>{int(es.meta.n_events)} events · {int(es.meta.n_issuers)} companies · {es.meta.first} → {es.meta.last}</div>
          </Card>
          <SkewCard es={es} />
        </div>
        <div className="grid g2">
          <Card title="Cumulative excess return after disclosure" desc="Mean buy-and-hold return minus SPY from the day after the report was filed.">
            {paths.data ? <PathChart rows={paths.data[sel]} dir={es.meta.direction} /> : <Loading />}
          </Card>
          <Card title="Placebo · same stocks, random dates" desc="200 replications; gold line = real signal.">
            <PlaceboChart p={d.placebo[sel]} />
          </Card>
          <Card title="Calendar-time portfolio (net of costs)" desc={`Equal weight, ${d.config.portfolio_hold_days}-day holding. Growth of $1.`}>
            {curves.data ? <CurveChart c={curves.data[sel]} /> : <Loading />}
          </Card>
          <PortfolioCard p={d.portfolios[sel]} sample={sample} />
          <Card title="Stability by year"><YearChart rows={es.by_year} /></Card>
          <Card title="Robustness of the headline number"><Robust es={es} /></Card>
        </div>
      </Section>

      <Section title="Two informed groups agreeing">
        <div className="grid g2">
          <ComboCard c={d.combo_insider} days={d.config.insider_window_days} />
          <LagChart lag={lag} />
        </div>
      </Section>

      <Section title="Who trades, and what was left out">
        <div className="grid g2">
          <Card title="Most active buyers" desc="Purchase events (one per member, report and company). Spouse and joint accounts are attributed to the member.">
            <table className="t"><thead><tr><th>Member</th><th className="r">Buy events</th><th className="r">Share</th></tr></thead>
              <tbody>{Cn.top_traders.map((t: Json) => <tr key={t.member}><td>{t.member}</td><td className="r num">{int(t.buy_events)}</td><td className="r num">{pct(t.share, 1, false)}</td></tr>)}</tbody></table>
          </Card>
          <Card title="Exclusions (reason codes)" desc={`Every disclosed line is kept with a reason code; only open-market buys and sells of listed common stock enter the study. ${int(D.rows.ticker_reused_repriced)} trades in later-reused tickers were re-priced to the company actually traded.`}>
            <table className="t"><thead><tr><th>Reason</th><th className="r">Lines</th></tr></thead>
              <tbody>{Object.entries(D.rows.exclusions as Record<string, number>).map(([k, v]) => <tr key={k}><td><span className="mono dim">{k}</span> <span className="muted">{REASONS[k] ?? ""}</span></td><td className="r num">{int(v)}</td></tr>)}</tbody></table>
            <div className="dim" style={{ marginTop: 8, fontSize: 12 }}>Owners of included trades: {Object.entries(D.rows.owner as Record<string, number>).map(([k, v]) => `${k} ${int(v)}`).join(" · ")}.</div>
          </Card>
          <Card title="Committee and leadership tests" desc="How the special signals were built, and what limits them.">
            <div className="muted" style={{ fontSize: 13 }}>{D.committee.note} Share of purchases with a known committee roster: <b>{pct(D.committee.known_share_of_buys, 0, false)}</b>.</div>
            <div className="dim" style={{ marginTop: 8, fontSize: 12 }}>Committee → industry map: {Object.entries(D.committee.map as Record<string, number[][]>).map(([k, v]) => `${k} (SIC ${v.map((r) => `${r[0]}–${r[1]}`).join(", ")})`).join("; ")}.</div>
          </Card>
          <Card title="Known-answer check" desc="Facts that must hold if parsing and member matching work.">
            <div className="muted" style={{ fontSize: 13 }}>{d.known_answers.note}</div>
            <div style={{ marginTop: 8 }}>Pelosi lines parsed: <b>{int(d.known_answers.pelosi_rows)}</b> · made by spouse: <b>{pct(d.known_answers.pelosi_spouse_share, 0, false)}</b> · Speaker flag while Speaker: <b>{pct(d.known_answers.pelosi_speaker_flag_share_2019_2022, 0, false)}</b></div>
            <div className="dim" style={{ marginTop: 8, fontSize: 12 }}>Filers matched to a member record: {pct(F.member_matched, 1, false)}.</div>
          </Card>
        </div>
      </Section>

      <Section title="Threshold sensitivity (no parameter was optimised)">
        <Card><Grid rows={d.robustness_grid} /></Card>
      </Section>
    </div>
  );
}

function WeightTable({ d, keys, sample }: { d: Json; keys: string[]; sample: Sample }) {
  return (
    <table className="t"><thead><tr><th>Signal</th><th className="r">Events</th><th className="r">Equal-weight</th><th className="r">t</th><th className="r">Midpoint-weight</th><th className="r">t</th><th className="r">Placebo p (wtd)</th><th className="r">Holm p (wtd)</th><th className="r">Top-5 events' weight</th></tr></thead>
      <tbody>{keys.map((k) => {
        const u = d.event_study[k][sample]?.["60"] ?? {}, w = d.weighted[k]?.[sample]?.["60"] ?? {};
        return <tr key={k}><td>{d.event_study[k].meta.name}</td><td className="r num">{int(u.n)}</td>
          <td className={`r num ${u.mean >= 0 ? "pos" : "neg"}`}>{pct(u.mean, 2)}</td><td className="r num">{num(u.t, 2)}</td>
          <td className={`r num ${w.mean >= 0 ? "pos" : "neg"}`}>{pct(w.mean, 2)}</td><td className="r num">{num(w.t, 2)}</td>
          <td className="r num">{num(d.weighted[k]?.placebo?.p_empirical, 3)}</td><td className="r num">{num(d.weighted[k]?.p_holm_primary, 3)}</td>
          <td className="r num">{pct(w.top5_weight_share, 0, false)}</td></tr>;
      })}</tbody></table>
  );
}

function ComboCard({ c, days }: { c: Json; days: number }) {
  const r = c["60"];
  return (
    <Card title="Member buy + earlier insider buy" desc={`Member purchases filed within ${days} days after a corporate insider's open-market purchase of the same company was public, vs. all other member purchases. 60-day excess return.`}>
      <table className="t"><thead><tr><th></th><th className="r">Events</th><th className="r">Mean</th><th className="r">t</th></tr></thead>
        <tbody>
          <tr><td>With insider buy</td><td className="r num">{int(r.with_insider.n)}</td><td className="r num">{pct(r.with_insider.mean, 2)}</td><td className="r num">{num(r.with_insider.t, 2)}</td></tr>
          <tr><td>Without</td><td className="r num">{int(r.without.n)}</td><td className="r num">{pct(r.without.mean, 2)}</td><td className="r num">{num(r.without.t, 2)}</td></tr>
          {r.difference && <tr><td><b>Difference</b></td><td></td><td className="r num"><b>{pct(r.difference.mean, 2)}</b></td><td className="r num">{num(r.difference.t, 2)} (p {num(r.difference.p, 2)})</td></tr>}
        </tbody></table>
      <div className="dim" style={{ marginTop: 10, fontSize: 12 }}>{r.difference && r.difference.p < 0.05 ? (r.difference.mean > 0 ? "Agreement adds information here." : "Agreement is followed by weaker returns.") : "Agreement between the two groups does not change the outcome measurably."}</div>
    </Card>
  );
}

function LagChart({ lag }: { lag: Json }) {
  const rows: Json[] = lag.hist;
  const option = useMemo(() => ({
    grid: { left: 50, right: 16, top: 20, bottom: 34 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: rows.map((r) => (r.hi == null ? `${r.lo}+` : `${r.lo}–${r.hi - 1}`)), name: "days from trade to filing", nameLocation: "middle", nameGap: 24, ...axis({ splitLine: { show: false } }) },
    yAxis: { type: "value", ...axis() },
    series: [{ type: "bar", data: rows.map((r) => ({ value: r.n, itemStyle: { color: r.lo >= 45 ? C.neg : C.gold } })) }],
  }), [rows]);
  return (
    <Card title="Reporting lag distribution" desc={`Median ${num(lag.median, 0)} days, 90th percentile ${num(lag.p90, 0)}. Red bars are past the 45-day legal deadline. Returns between the trade and the filing belong to the member, not to anyone copying them.`}>
      <Chart option={option} height={230} />
    </Card>
  );
}
