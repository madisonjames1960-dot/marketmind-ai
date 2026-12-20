"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BrainCircuit, CheckCircle2, ChevronDown, CircleAlert, CircleSlash, Info, Play, Power, RefreshCw, TriangleAlert, XCircle } from "lucide-react";
import { RulesView } from "@/components/lab/parts";
import { api } from "@/lib/api";
import { pct, shortDate } from "@/lib/lab";
import {
  ACTIVE, PF, R, VERDICT_LABEL, ago, useStudyDriver, type Decision, type GridRow, type Health, type MindStatus, type MindSummary,
  type NowReading, type Results, type RunDetail, type VerdictCode,
} from "@/lib/mind";

type Tab = "now" | "evidence" | "types" | "strategies" | "health" | "watch";
const TABS: [Tab, string][] = [["now", "Right now"], ["evidence", "Evidence"], ["types", "By market type"], ["strategies", "Strategies"],
  ["health", "Health"], ["watch", "Watch & log"]];
const TONE = { up: "border-up/30 bg-up/10 text-up", warn: "border-warn/30 bg-warn/10 text-warn", down: "border-down/30 bg-down/10 text-down",
  muted: "border-line bg-panel-2 text-muted" };
const btn = "inline-flex items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm hover:border-faint disabled:opacity-50";
const btnMain = "inline-flex items-center gap-1.5 rounded-xl bg-accent px-3.5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50";
const selectCls = "rounded-xl border border-line bg-panel-2 px-3 py-2 text-sm outline-none focus:border-accent";

function Pill({ v }: { v: VerdictCode | null | undefined }) {
  if (!v) return <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.muted}`}>Not studied</span>;
  const x = VERDICT_LABEL[v];
  return <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE[x.tone]}`}>{x.label}</span>;
}

function Card({ title, note, children, right }: { title: string; note?: string; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0"><h2 className="text-base font-semibold">{title}</h2>{note && <p className="mt-1 text-xs leading-relaxed text-faint">{note}</p>}</div>
        {right}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Bar({ value, tone = "accent" }: { value: number; tone?: "accent" | "up" | "warn" }) {
  const c = tone === "up" ? "bg-up" : tone === "warn" ? "bg-warn" : "bg-accent";
  return <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-2"><div className={`h-full rounded-full ${c}`} style={{ width: `${Math.max(2, Math.min(100, value))}%` }} /></div>;
}

function Check({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return <li className="flex items-start gap-2 text-sm">{ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-up" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />}<span>{children}</span></li>;
}

// ------------------------------------------------------------------ Right now

function NowTab({ symbol, tf, types }: { symbol: string; tf: string; types: Record<string, string> }) {
  const [d, setD] = useState<NowReading | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    setBusy(true); setErr("");
    api<NowReading>(`/mind/now?symbol=${encodeURIComponent(symbol)}&timeframe=${tf}`).then(setD).catch((e) => setErr(e.message)).finally(() => setBusy(false));
  }, [symbol, tf]);
  useEffect(() => { setD(null); load(); }, [load]);
  if (err) return <Card title="Right now"><p className="text-sm text-down">{err}</p><button onClick={load} className={`${btn} mt-3`}><RefreshCw className="h-4 w-4" />Try again</button></Card>;
  if (!d) return <Card title="Right now"><p className="text-sm text-muted">{busy ? "Reading the latest candles…" : "Loading…"}</p></Card>;
  const rd = d.reading;
  const label = rd.label_live || (d.regime ? types[d.regime] : "Not enough history");
  const conf = Math.round((rd.confidence || 0) * 100);
  const decisionTone = d.decision === "idea" ? "border-up/30 bg-up/10" : d.decision === "no_signal" ? "border-line bg-panel-2" : "border-warn/30 bg-warn/10";
  return (
    <div className="space-y-4">
      <Card title="Market type now" note={`From the last finished ${tf === "1day" ? "daily" : tf} candle${d.candle ? (tf === "1day" ? `, ${shortDate(d.candle, false)}` : `, which started ${shortDate(d.candle, true)}`) : ""}. Worked out by plain code from several measurements, no AI.`}
        right={<button onClick={load} disabled={busy} className={btn}><RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} />Refresh</button>}>
        <div className="grid gap-3 sm:grid-cols-4">
          <div className="sm:col-span-2">
            <p className="text-xl font-semibold">{label}</p>
            <div className="mt-2 flex items-center gap-2"><div className="flex-1"><Bar value={conf} tone={conf >= 60 ? "up" : conf >= 25 ? "warn" : "accent"} /></div>
              <span className="num text-xs text-muted">{conf}% sure</span></div>
            <p className="mt-2 text-sm leading-relaxed text-muted">{rd.reason_live || rd.reason}</p>
          </div>
          <div className="rounded-xl border border-line-soft bg-panel-2/60 p-3"><p className="text-[11px] text-faint">Trend direction</p>
            <p className="mt-1 text-sm font-medium">{rd.direction === "up" ? "Up" : rd.direction === "down" ? "Down" : "Flat"}</p></div>
          <div className="rounded-xl border border-line-soft bg-panel-2/60 p-3"><p className="text-[11px] text-faint">Volatility</p>
            <p className="mt-1 text-sm font-medium">{rd.volatility === "high" ? "High" : rd.volatility === "low" ? "Low" : "Normal"}</p></div>
        </div>
        {rd.runner_up && d.regime && <p className="mt-3 text-xs text-faint">Next closest: {types[rd.runner_up]}. {conf < 60 ? "When two types are close, confidence is lower and trades use half the normal risk (or none)." : ""}</p>}
      </Card>

      <section className={`rounded-2xl border p-4 sm:p-5 ${decisionTone}`} aria-live="polite">
        <p className="text-[11px] uppercase tracking-wide text-faint">Current decision</p>
        <p className="mt-1 text-base font-semibold">{d.decision === "idea" ? "Trade idea" : d.decision === "no_signal" ? "Waiting for a signal" : "NO TRADE"}</p>
        <p className="mt-1 text-sm leading-relaxed">{d.decision_text}</p>
        {d.study && <p className="mt-2 text-xs text-muted">Study: <Pill v={d.study.verdict} /> finished {ago(d.study.finished_at)}. {d.study.why}</p>}
        <p className="mt-2 text-xs text-faint">This page only shows the decision. Trade ideas are made only for markets you switch on in &quot;Watch &amp; log&quot;, and every idea still passes the safety checks.</p>
      </section>

      <Card title="Strategies considered for this market type" note="Ranked by how strong their past evidence is in this market type, after costs. Suitability is a summary of that evidence, not a promise.">
        {d.candidates.length === 0 ? <p className="text-sm text-muted">{d.regime === "abnormal" || d.regime === "unclear" ? "Market Mind never trades in this market type, so no strategy is considered." : "No study yet for this market, or no strategy traded in this market type."}</p> : (
          <ul className="space-y-3">{d.candidates.map((c) => (
            <li key={c.key} className="rounded-xl border border-line-soft bg-panel-2/40 p-3">
              <div className="flex items-start justify-between gap-2">
                <p className="text-sm font-medium">{c.key === d.pick && <span className="mr-1.5 rounded-full border border-up/30 bg-up/10 px-1.5 py-0.5 text-[10px] text-up">Chosen</span>}{c.name}</p>
                {c.ok ? <CheckCircle2 className="h-4 w-4 shrink-0 text-up" aria-label="Qualifies" /> : <CircleSlash className="h-4 w-4 shrink-0 text-faint" aria-label="Rejected" />}
              </div>
              <div className="mt-2 flex items-center gap-2"><div className="flex-1"><Bar value={c.suitability} tone={c.ok ? "up" : "accent"} /></div><span className="num w-20 text-right text-xs text-muted">{c.suitability}/100</span></div>
              <p className="num mt-1 text-[11px] text-faint">{c.trades} past trades · average {R(c.mean_r)} · {c.profit_factor != null && c.profit_factor >= 99 ? "no losing trades" : `wins ${c.profit_factor ?? "—"}× losses`}</p>
              <ul className="mt-1.5 space-y-0.5">{c.reasons.map((r, i) => <li key={i} className="text-xs leading-relaxed text-muted">{r}</li>)}</ul>
            </li>
          ))}</ul>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ Evidence

function EvidenceTab({ res, st }: { res: Results; st: MindStatus }) {
  const v = res.verdict;
  const rows = [
    { name: "Market Mind (choose by market type)", s: res.adaptive, strong: true, note: `${res.adaptive.half_size_trades} of its trades used half risk (fairly sure readings).` },
    ...res.baselines.filter((b) => b.key === "fair_rival").map((b) => ({ name: b.name, s: b, strong: false, note: b.note })),
    ...res.by_strategy.map((b) => ({ name: b.name, s: b, strong: false, note: "This strategy alone, as written, on the same unseen pieces." })),
  ];
  const hold = res.baselines.find((b) => b.key === "buy_hold");
  return (
    <div className="space-y-4">
      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-2"><Pill v={v.code} />
          {res.live_allowed ? <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.up}`}>May suggest trades</span> : <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.warn}`}>Won&apos;t suggest trades</span>}</div>
        <p className="mt-3 text-sm leading-relaxed">{v.text}</p>
        <ul className="mt-3 space-y-1.5">{v.checks.map((c) => <Check key={c.label} ok={c.ok}>{c.label} <span className="text-faint">— {c.detail}</span></Check>)}</ul>
        <p className="mt-3 text-xs leading-relaxed text-faint">Prices {shortDate(res.first_candle)} to {shortDate(res.last_candle)} ({res.candles.toLocaleString()} candles). Unseen-data test from {shortDate(res.test_from)}: {st.rules.wf_pieces} pieces, each traded with choices made only from trades that had finished before it. {res.configs} strategy settings were compared. Costs come off every trade.</p>
      </section>

      <Card title="Against simple rivals, on the same unseen data" note="R = the amount risked on a trade. +10R means it made ten times the amount risked per trade, in total, after costs.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-sm">
            <thead className="text-xs text-faint"><tr><th className="pb-2 text-left font-normal">Approach</th><th className="pb-2 pr-3 text-right font-normal">Trades</th>
              <th className="pb-2 pr-3 text-right font-normal">Total</th><th className="pb-2 pr-3 text-right font-normal">Per trade</th>
              <th className="pb-2 pr-3 text-right font-normal">Wins ÷ losses</th><th className="pb-2 pr-3 text-right font-normal">Biggest drop</th>
              <th className="pb-2 text-right font-normal">Double costs</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className={`border-t border-line-soft ${r.strong ? "bg-accent-soft/40" : ""}`} title={r.note}>
                  <th scope="row" className={`py-2 pr-3 text-left text-xs ${r.strong ? "font-semibold" : "font-normal text-muted"}`}>{r.name}</th>
                  <td className="num py-2 pr-3 text-right">{r.s.trades ?? 0}</td>
                  <td className={`num py-2 pr-3 text-right ${(r.s.total_r ?? 0) >= 0 ? "text-up" : "text-down"}`}>{R(r.s.total_r ?? 0, 1)}</td>
                  <td className="num py-2 pr-3 text-right">{R(r.s.mean_r)}</td>
                  <td className="num py-2 pr-3 text-right">{PF(r.s.profit_factor)}</td>
                  <td className="num py-2 pr-3 text-right text-down">{r.s.max_drawdown_r ? `−${r.s.max_drawdown_r.toFixed(1)}R` : "0R"}</td>
                  <td className={`num py-2 text-right ${(r.s.total_r_double_costs ?? 0) >= 0 ? "text-up" : "text-down"}`}>{R(r.s.total_r_double_costs ?? 0, 1)}</td>
                </tr>
              ))}
              <tr className="border-t border-line-soft"><th scope="row" className="py-2 pr-3 text-left text-xs font-normal text-muted">Not trading</th><td className="num py-2 pr-3 text-right">0</td><td className="num py-2 pr-3 text-right">0R</td><td colSpan={4} /></tr>
            </tbody>
          </table>
        </div>
        <ul className="mt-3 space-y-1 text-xs leading-relaxed text-faint">
          {hold && <li>Buy and hold over the same time: {pct(hold.return_pct ?? 0)} (puts the whole account in the market, so it isn&apos;t risk-matched).</li>}
          <li>With hindsight, the best single strategy was {res.hindsight_best.name} ({R(res.hindsight_best.total_r, 1)}). That is picked after seeing the results, so it isn&apos;t a fair test.</li>
          <li>At {Number(st.risk_pct)}% risk, Market Mind&apos;s result works out to {pct(res.adaptive.return_pct ?? 0)} on the account. {res.adaptive.placeable_pct !== null && `With ${"$"}${st.start_money} and ${st.risk_pct}% risk, ${res.adaptive.placeable_pct}% of its trades would have been big enough for the broker's smallest size.`}</li>
        </ul>
      </Card>

      <Card title="Piece by piece" note="Each piece is unseen when it is traded. Green: Market Mind made money in that piece.">
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">{res.pieces.map((p, i) => (
          <div key={i} className={`rounded-xl border p-2.5 ${p.total_r > 0 ? "border-up/30 bg-up/5" : "border-line-soft bg-panel-2/40"}`}>
            <p className="text-[10px] text-faint">{shortDate(p.from)}</p>
            <p className={`num mt-1 text-sm font-medium ${p.total_r > 0 ? "text-up" : p.total_r < 0 ? "text-down" : ""}`}>{R(p.total_r, 1)}</p>
            <p className="num text-[10px] text-faint">{p.trades} trades</p>
            <p className="num mt-1 text-[10px] text-faint">rival {R(p.rival_total_r, 1)}</p>
          </div>
        ))}</div>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ By market type

function TypesTab({ res, types }: { res: Results; types: Record<string, string> }) {
  const order = Object.keys(types).filter((k) => k in res.model);
  const nameOf = (k: string | null) => {
    if (!k) return null;
    for (const s of res.library) for (const c of s.configs) if (c.key === k) return `${s.name} (${c.label})`;
    return k;
  };
  return (
    <div className="space-y-4">
      <Card title="What Market Mind does in each market type" note="Built from every finished past trade. A strategy is chosen only if it passes all the evidence rules; otherwise NO TRADE.">
        <ul className="space-y-2">{order.map((reg) => {
          const cell = res.model[reg];
          const top = cell.candidates[0];
          return (
            <li key={reg} className="rounded-xl border border-line-soft bg-panel-2/40 p-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <p className="text-sm font-medium">{types[reg]}</p>
                <span className="num text-[11px] text-faint">{res.regime_share[reg] ?? 0}% of the time · lately {res.regime_recent[reg] ?? 0}%</span>
              </div>
              <p className={`mt-1 text-sm ${cell.pick ? "text-up" : "text-muted"}`}>{cell.pick ? `Uses ${nameOf(cell.pick)}` : "NO TRADE"}</p>
              <p className="mt-0.5 text-xs leading-relaxed text-faint">{cell.always_no_trade || (top ? top.reasons[0] : "No strategy traded in this market type.")}</p>
            </li>
          );
        })}</ul>
      </Card>

      <Card title="Each strategy in each market type" note="Average result per trade after costs (best of its three settings), and the number of trades. Grey: fewer than 20 trades, too few to trust.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] text-xs">
            <thead className="text-faint"><tr><th className="p-2 text-left font-normal">Strategy</th>
              {Object.keys(types).filter((k) => k !== "abnormal" && k !== "unclear").map((k) => <th key={k} className="p-2 text-right font-normal">{types[k]}</th>)}</tr></thead>
            <tbody>{res.matrix.map((row) => (
              <tr key={row.key} className="border-t border-line-soft">
                <th scope="row" className="p-2 text-left font-normal text-muted">{row.name}</th>
                {Object.keys(types).filter((k) => k !== "abnormal" && k !== "unclear").map((k) => {
                  const c = row.cells[k] || { trades: 0 };
                  const few = c.trades < 20;
                  return <td key={k} className={`num p-2 text-right ${few ? "text-faint" : (c.mean_r ?? 0) > 0 ? "text-up" : "text-down"}`}>
                    {c.trades ? <>{R(c.mean_r)}<span className="block text-[10px] text-faint">{c.trades}</span></> : "—"}</td>;
                })}
              </tr>
            ))}</tbody>
          </table>
        </div>
      </Card>

      <Card title="Do the market types mean anything?" note="A plain check: what price did over the next 10 candles after each label. High volatility should be followed by bigger moves than low volatility; strong trends should usually keep going. Shown for honesty only; it isn't used to trade.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[420px] text-sm">
            <thead className="text-xs text-faint"><tr><th className="pb-2 text-left font-normal">Market type</th><th className="pb-2 pr-3 text-right font-normal">Candles</th>
              <th className="pb-2 pr-3 text-right font-normal">Next 10 candles&apos; range</th><th className="pb-2 text-right font-normal">Kept going its way</th></tr></thead>
            <tbody>{Object.entries(res.regime_check).map(([k, c]) => (
              <tr key={k} className="border-t border-line-soft"><th scope="row" className="py-2 pr-3 text-left text-xs font-normal text-muted">{types[k] ?? k}</th>
                <td className="num py-2 pr-3 text-right">{c.candles.toLocaleString()}</td><td className="num py-2 pr-3 text-right">{c.next_range_pct.toFixed(2)}%</td>
                <td className="num py-2 text-right">{c.went_with_trend_pct === null ? "—" : `${c.went_with_trend_pct}%`}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ Strategies

function StrategiesTab({ st, reload }: { st: MindStatus; reload: () => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [pick, setPick] = useState("");
  const [msg, setMsg] = useState("");
  const add = async () => {
    setMsg("");
    try { await api("/mind/library", { method: "POST", body: { run_id: pick } }); setPick(""); reload(); setMsg("Added. The next study of each market includes it."); }
    catch (e) { setMsg((e as Error).message); }
  };
  const remove = async (id: string) => { await api(`/mind/library/${id}`, { method: "DELETE" }).catch(() => {}); reload(); };
  return (
    <div className="space-y-4">
      <Card title="The strategy library" note={`Each strategy is tried in 3 settings. None is assumed to work: the evidence decides, market type by market type. "Designed for" is only the idea behind it.`}>
        <ul className="space-y-2">{st.library.map((s) => (
          <li key={s.key} className="rounded-xl border border-line-soft bg-panel-2/40">
            <button onClick={() => setOpen(open === s.key ? null : s.key)} aria-expanded={open === s.key} className="flex w-full items-start justify-between gap-2 p-3 text-left">
              <span className="min-w-0"><span className="block text-[11px] text-faint">{s.family}</span><span className="block text-sm font-medium">{s.name}</span>
                {s.designed_for.length > 0 && <span className="mt-0.5 block text-xs text-muted">Designed for: {s.designed_for.join(", ").toLowerCase()}</span>}</span>
              <ChevronDown className={`mt-1 h-4 w-4 shrink-0 text-faint transition ${open === s.key ? "rotate-180" : ""}`} />
            </button>
            {open === s.key && <div className="space-y-3 border-t border-line-soft p-3">
              <p className="text-sm leading-relaxed text-muted">{s.idea}</p><RulesView plain={s.plain} />
              {s.id && <button onClick={() => remove(s.id!)} className={btn}>Remove from the library</button>}
            </div>}
          </li>
        ))}</ul>
      </Card>
      <Card title="Add your own strategy" note="Pick a Strategy Lab test. Its rules join the library and are studied like the others. Nothing trades from it unless a study proves it.">
        {st.lab_tests.length === 0 ? <p className="text-sm text-muted">No finished Strategy Lab tests yet.</p> : (
          <div className="flex flex-wrap gap-2">
            <select value={pick} onChange={(e) => setPick(e.target.value)} className={`${selectCls} min-w-0 flex-1`} aria-label="Strategy Lab test">
              <option value="">Choose a test…</option>
              {st.lab_tests.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.symbol} {t.timeframe}{t.verdict ? ` · ${t.verdict}` : ""}</option>)}
            </select>
            <button onClick={add} disabled={!pick} className={btnMain}>Add</button>
          </div>
        )}
        {msg && <p className="mt-2 text-xs text-muted">{msg}</p>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ Health

function HealthTab({ types }: { types: Record<string, string> }) {
  const [h, setH] = useState<Health | null>(null);
  useEffect(() => { api<Health>("/mind/health").then(setH).catch(() => setH({ markets: [], strategies: [] })); }, []);
  if (!h) return <Card title="Health"><p className="text-sm text-muted">Loading…</p></Card>;
  return (
    <div className="space-y-4">
      <Card title="Each market studied" note="Is the evidence fresh, has the market changed lately, did any strategy lose its edge, and do live results match the study?">
        {h.markets.length === 0 ? <p className="text-sm text-muted">No studies yet.</p> : <ul className="space-y-2">{h.markets.map((m) => (
          <li key={`${m.symbol}${m.timeframe}`} className="rounded-xl border border-line-soft bg-panel-2/40 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm font-medium">{m.market} · {m.timeframe}</p>
              <span className={`rounded-full border px-2 py-0.5 text-[11px] ${m.status === "ok" ? TONE.up : m.status === "warn" ? TONE.warn : TONE.down}`}>{m.status === "ok" ? "Healthy" : m.status === "warn" ? "Check" : "Problem"}</span>
            </div>
            <p className="num mt-1 text-xs text-faint">Study {m.age_days} days old · <Pill v={m.verdict} /> · market change score {m.drift_psi} (above 0.25 = clearly different lately)</p>
            {m.flags.map((f, i) => <p key={i} className={`mt-1.5 flex gap-1.5 text-xs ${f.level === "bad" ? "text-down" : "text-warn"}`}><TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />{f.text}</p>)}
            {m.changes.map((c, i) => <p key={i} className="mt-1 text-xs text-muted">{c.text}</p>)}
            {m.live.trades > 0 && <p className="num mt-1 text-xs text-muted">Live trades from Market Mind: {m.live.trades}, average {R(m.live.mean_r)} (study expected {R(m.live.expected_mean_r)}).</p>}
            {Object.keys(m.picks).length > 0 && <p className="mt-1 text-xs text-faint">Chosen now: {Object.entries(m.picks).map(([k, v]) => `${types[k]}: ${v}`).join(" · ")}</p>}
          </li>
        ))}</ul>}
      </Card>
      <Card title="Strategies across markets" note="Which strategies qualify in several markets, and which only work under specific conditions.">
        {h.strategies.length === 0 ? <p className="text-sm text-muted">No strategy has qualified anywhere yet. That is a normal, honest result with little data.</p> :
          <ul className="space-y-2">{h.strategies.map((s) => <li key={s.key} className="text-sm"><span className="font-medium">{s.name}</span><span className="block text-xs text-muted">{s.text}</span></li>)}</ul>}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ Watch & log

function WatchTab({ st, symbol, tf, reload }: { st: MindStatus; symbol: string; tf: string; reload: () => void }) {
  const [acct, setAcct] = useState("");
  const [msg, setMsg] = useState("");
  const [log, setLog] = useState<Decision[] | null>(null);
  const loadLog = useCallback(() => { api<Decision[]>(`/mind/decisions?symbol=${encodeURIComponent(symbol)}&timeframe=${tf}&limit=50`).then(setLog).catch(() => setLog([])); }, [symbol, tf]);
  useEffect(loadLog, [loadLog]);
  const on = async () => {
    setMsg("");
    try { await api("/mind/activations", { method: "POST", body: { account_id: acct, symbol, timeframe: tf } }); reload(); setMsg("Switched on. It checks after each candle closes."); }
    catch (e) { setMsg((e as Error).message); }
  };
  const off = async (id: string) => { await api(`/mind/activations/${id}`, { method: "DELETE" }).catch(() => {}); reload(); };
  const mine = st.activations;
  return (
    <div className="space-y-4">
      <Card title="Let Market Mind watch this market" note="After every candle it records its decision. It suggests trades only when this market's newest study is proven. Each idea passes the safety checks and, unless you chose Fully Autonomous on a paper or demo account, waits for your tap. Real money stays locked as before.">
        {st.accounts.length === 0 ? <p className="text-sm text-muted">Add a paper account on the Connections page first.</p> : (
          <div className="flex flex-wrap gap-2">
            <select value={acct} onChange={(e) => setAcct(e.target.value)} className={`${selectCls} min-w-0 flex-1`} aria-label="Account">
              <option value="">Choose an account…</option>
              {st.accounts.map((a) => <option key={a.id} value={a.id}>{a.label} ({a.money}{a.can_trade_now ? "" : ", trading not switched on"})</option>)}
            </select>
            <button onClick={on} disabled={!acct} className={btnMain}><Power className="h-4 w-4" />Switch on</button>
          </div>
        )}
        {msg && <p className="mt-2 text-xs text-muted">{msg}</p>}
        {mine.length > 0 && <ul className="mt-4 space-y-2">{mine.map((a) => (
          <li key={a.id} className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-line-soft bg-panel-2/40 p-3">
            <span className="min-w-0 text-sm"><span className="font-medium">{a.market} · {a.timeframe}</span> <span className="text-faint">on {a.account} ({a.money})</span>
              <span className="block text-xs text-muted">{a.last_note || "Waiting for the next candle to close."}</span></span>
            <button onClick={() => off(a.id)} className={btn}>Switch off</button>
          </li>
        ))}</ul>}
      </Card>
      <Card title="Decision log" note="Every candle's decision for this market, newest first. It can't be edited." right={<button onClick={loadLog} className={btn}><RefreshCw className="h-4 w-4" />Refresh</button>}>
        {!log ? <p className="text-sm text-muted">Loading…</p> : log.length === 0 ? <p className="text-sm text-muted">No decisions yet. Switch Market Mind on for this market to start the log.</p> : (
          <ul className="space-y-2">{log.map((d) => (
            <li key={d.id} className="rounded-xl border border-line-soft bg-panel-2/40 p-3">
              <p className="num text-[11px] text-faint">{shortDate(d.candle || d.at, true)} · {d.regime_label ?? "—"}{d.confidence !== null ? ` · ${Math.round(d.confidence * 100)}% sure` : ""}</p>
              <p className="mt-1 text-sm">{d.summary}</p>
            </li>
          ))}</ul>
        )}
      </Card>
    </div>
  );
}

// ------------------------------------------------------------------ the page

export default function MarketMindPage() {
  const [st, setSt] = useState<MindStatus | null>(null);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState<{ symbol: string; tf: string } | null>(null);
  const detailRef = useRef<HTMLElement>(null);
  const [tab, setTab] = useState<Tab>("now");
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [running, setRunning] = useState<MindSummary | null>(null);
  const [startErr, setStartErr] = useState("");
  const [addSym, setAddSym] = useState("");
  const [addTf, setAddTf] = useState("4h");

  const loadStatus = useCallback(() => { api<MindStatus>("/mind/status").then((s) => { setSt(s); setSel((old) => old ?? (s.grid[0] ? { symbol: s.grid[0].symbol, tf: s.grid[0].timeframe } : null)); }).catch((e) => setErr(e.message)); }, []);
  useEffect(loadStatus, [loadStatus]);
  const row: GridRow | undefined = useMemo(() => st?.grid.find((g) => sel && g.symbol === sel.symbol && g.timeframe === sel.tf), [st, sel]);

  useEffect(() => {
    setDetail(null); setStartErr("");
    const latest = row?.latest;
    if (!latest) { setRunning(null); return; }
    if (ACTIVE.includes(latest.status)) { setRunning(latest); return; }
    setRunning(null);
    const done = latest.status === "done" ? latest.id : null;
    if (done) api<RunDetail>(`/mind/runs/${done}`).then(setDetail).catch(() => {});
    else api<MindSummary[]>(`/mind/runs?symbol=${encodeURIComponent(row!.symbol)}&timeframe=${row!.timeframe}`).then((rs) => {
      const d = rs.find((r) => r.status === "done");
      if (d) api<RunDetail>(`/mind/runs/${d.id}`).then(setDetail).catch(() => {});
    }).catch(() => {});
  }, [row]);

  const onUpdate = useCallback((s: MindSummary) => { setRunning(s); if (!ACTIVE.includes(s.status)) { setRunning(null); loadStatus(); } }, [loadStatus]);
  useStudyDriver(running, onUpdate);

  const start = async (symbol: string, tf: string) => {
    setStartErr("");
    try { const r = await api<MindSummary>("/mind/runs", { method: "POST", body: { symbol, timeframe: tf } }); setSel({ symbol, tf }); setRunning(r); loadStatus(); }
    catch (e) { setStartErr((e as Error).message); }
  };

  if (err) return <div className="mx-auto max-w-4xl px-4 py-10 text-sm text-down">{err}</div>;
  if (!st) return <div className="mx-auto max-w-4xl px-4 py-10 text-sm text-muted">Loading…</div>;
  const res = detail?.results;
  const r = st.rules;
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><BrainCircuit className="h-5 w-5 text-accent" /></div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Market Mind</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted">Reads what kind of market it is, then uses a strategy that has proven itself in that kind of market. When none has, it says NO TRADE.</p>
        </div>
      </div>

      <details className="mt-5 rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <summary className="flex cursor-pointer items-center gap-2 text-sm font-semibold"><Info className="h-4 w-4 text-accent" />How it decides</summary>
        <ol className="mt-3 grid gap-3 text-sm text-muted sm:grid-cols-2">
          <li><span className="text-text">1. Market type.</span> Ten types (strong uptrend, range, squeeze and so on) from several measurements, with how sure it is. Unclear or news-driven: no trade.</li>
          <li><span className="text-text">2. Evidence.</span> Ten strategies, three settings each, tested on past prices with costs. Each trade is filed under the market type it started in.</li>
          <li><span className="text-text">3. Strict rules.</span> A strategy is used in a market type only with at least {r.min_trades} past trades there, average at least +{r.min_expectancy_r}R after costs, wins {r.profit_factor}× losses, a {r.confidence_level_pct}% cautious estimate above zero, and not losing lately.</li>
          <li><span className="text-text">4. Proof first.</span> The whole method is tested on {r.wf_pieces} unseen pieces against simple rivals. Only if it wins (made money in {r.wf_good_pieces}+ pieces, held up with double costs, beat the best single strategy) can it suggest trades.</li>
          <li><span className="text-text">5. Safety stays separate.</span> Every idea goes through the same risk engine: loss limits, drawdown stop, losing-streak pause, the limit for all open trades and the emergency stop. Market Mind can only ask for less risk, never more.</li>
          <li><span className="text-text">6. No quick retuning.</span> A market&apos;s study can be updated about once a day and is used for at most {r.max_age_days} days. A few trades can never change a choice.</li>
        </ol>
      </details>

      {!st.twelvedata_connected && <p className="mt-3 flex gap-2 text-xs text-warn"><CircleAlert className="h-4 w-4 shrink-0" />Forex and gold prices aren&apos;t connected on the server, so only crypto can be studied.</p>}

      <section className="mt-5" aria-label="Markets">
        <div className="grid grid-cols-2 gap-2 lg:grid-cols-3">{st.grid.map((g) => {
          const active = sel?.symbol === g.symbol && sel?.tf === g.timeframe;
          const run = running && running.symbol === g.symbol && running.timeframe === g.timeframe ? running : g.latest;
          return (
            <button key={`${g.symbol}${g.timeframe}`} onClick={() => {
                setSel({ symbol: g.symbol, tf: g.timeframe }); setTab("now");
                // on a phone the details are far below the cards, so bring them into view
                if (window.innerWidth < 640) setTimeout(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
              }}
              className={`rounded-2xl border p-3 text-left transition ${active ? "border-accent bg-accent-soft/40" : "border-line bg-panel hover:border-faint"}`}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-2"><span className="text-sm font-medium leading-tight">{g.market}</span><span className="text-[11px] text-faint">{g.timeframe_label}</span></div>
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                {run && ACTIVE.includes(run.status) ? <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.muted}`}>Studying… {run.progress}%</span> :
                  run?.status === "failed" ? <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.down}`}>Study stopped</span> : <Pill v={run?.verdict} />}
                {g.usable && <span className={`rounded-full border px-2 py-0.5 text-[11px] ${TONE.up}`}>May suggest trades</span>}
              </div>
              {run?.finished_at && <p className="mt-1.5 text-[11px] text-faint">Updated {ago(run.finished_at)}</p>}
            </button>
          );
        })}</div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select value={addSym} onChange={(e) => setAddSym(e.target.value)} className={`${selectCls} min-w-0 flex-1 sm:flex-none`} aria-label="Another market">
            <option value="">Study another market…</option>
            {st.markets.map((m) => <option key={m.symbol} value={m.symbol}>{m.name}{m.long_only ? " (buy only)" : ""}</option>)}
          </select>
          <select value={addTf} onChange={(e) => setAddTf(e.target.value)} className={selectCls} aria-label="Timeframe">
            {Object.entries(st.timeframes).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <button onClick={() => addSym && start(addSym, addTf)} disabled={!addSym} className={btn}><Play className="h-4 w-4" />Study it</button>
        </div>
      </section>

      {sel && row && (
        <section ref={detailRef} className="mt-6 scroll-mt-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div><h2 className="text-lg font-semibold">{row.market} · {row.timeframe_label}</h2>
              <p className="text-xs text-muted">{row.why}</p></div>
            <button onClick={() => start(row.symbol, row.timeframe)} disabled={!!running} className={btnMain}><Play className="h-4 w-4" />{row.latest ? "Update the study" : "Run the study"}</button>
          </div>
          {startErr && <p className="mt-2 text-sm text-warn">{startErr}</p>}
          {running && running.symbol === row.symbol && running.timeframe === row.timeframe && (
            <div className="mt-3 rounded-2xl border border-accent/30 bg-accent-soft p-4" aria-live="polite">
              <p className="text-sm font-medium">{running.step || "Working…"}</p>
              <div className="mt-3 h-2 overflow-hidden rounded-full bg-panel-2"><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.max(4, running.progress)}%` }} /></div>
              <p className="mt-2 text-xs text-muted">Keep this page open. The study only moves forward while it&apos;s open.</p>
            </div>
          )}
          {row.latest?.status === "failed" && !running && <p className="mt-3 rounded-xl border border-down/30 bg-down/10 p-3 text-sm text-muted">The last study stopped: {row.latest.error}</p>}

          <div className="mt-4 -mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0" role="tablist">
            <div className="flex w-max gap-1 rounded-xl border border-line bg-panel p-1">{TABS.map(([k, l]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={`whitespace-nowrap rounded-lg px-3 py-1.5 text-sm ${tab === k ? "bg-accent text-white" : "text-muted hover:text-text"}`}>{l}</button>
            ))}</div>
          </div>
          <div className="mt-4">
            {tab === "now" && <NowTab symbol={row.symbol} tf={row.timeframe} types={st.types} />}
            {(tab === "evidence" || tab === "types") && (!res ? <Card title={tab === "evidence" ? "Evidence" : "By market type"}><p className="text-sm text-muted">No finished study for this market yet. Press &quot;Run the study&quot;; it takes about a minute and only uses free price data.</p></Card>
              : tab === "evidence" ? <EvidenceTab res={res} st={st} /> : <TypesTab res={res} types={st.types} />)}
            {tab === "strategies" && <StrategiesTab st={st} reload={loadStatus} />}
            {tab === "health" && <HealthTab types={st.types} />}
            {tab === "watch" && <WatchTab st={st} symbol={row.symbol} tf={row.timeframe} reload={loadStatus} />}
          </div>
        </section>
      )}
    </div>
  );
}
