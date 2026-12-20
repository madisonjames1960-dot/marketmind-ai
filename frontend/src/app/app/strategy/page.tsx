"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { BookOpen, CheckCircle2, ChevronRight, CircleAlert, FlaskConical, Info } from "lucide-react";
import { GateList, VerdictPill } from "@/components/lab/parts";
import { RunRow } from "@/components/lab/RunRow";
import { api } from "@/lib/api";
import { type LabStatus, type LabStrategyRow, type RunSummary } from "@/lib/lab";

type Tab = "strategies" | "tests";

function Chip({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] ${ok ? "border-up/30 bg-up/10 text-up" : "border-warn/30 bg-warn/10 text-warn"}`}>
      {ok ? <CheckCircle2 className="h-3 w-3" /> : <CircleAlert className="h-3 w-3" />}{children}
    </span>
  );
}

const RULES_STATE: Record<string, string> = {
  confirmed: "Rules ready to test", to_check: "Rules waiting for your check", none_testable: "Rules can't be tested yet",
};

export default function StrategyLabPage() {
  const [tab, setTab] = useState<Tab>("strategies");
  const [status, setStatus] = useState<LabStatus | null>(null);
  const [rows, setRows] = useState<LabStrategyRow[] | null>(null);
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    api<LabStatus>("/lab/status").then(setStatus).catch(() => {});
    api<LabStrategyRow[]>("/lab/strategies").then(setRows).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => { if (tab === "tests") api<RunSummary[]>("/lab/runs").then(setRuns).catch((e) => setErr(e.message)); }, [tab]);

  const ready = (rows ?? []).filter((r) => r.rules_complete);
  const notReady = (rows ?? []).filter((r) => !r.rules_complete);
  const c = status?.checks;
  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><FlaskConical className="h-5 w-5 text-accent" /></div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Strategy Lab</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted">Test strategies from your Academy on past prices, with real costs. Four checks show whether a strategy holds up or only looks good on paper.</p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {status && <Chip ok={status.ai_connected}>{status.ai_connected ? "AI connected: turns written rules into test rules" : "AI not connected: rules can't be turned into tests"}</Chip>}
        {status && <Chip ok={status.twelvedata_connected}>{status.twelvedata_connected ? "Forex, gold and share prices connected" : "Twelve Data not connected: crypto only"}</Chip>}
      </div>

      <section className="mt-5 rounded-2xl border border-line bg-panel p-4 sm:p-5" aria-label="How a test works">
        <h2 className="text-sm font-semibold">How a test works</h2>
        <ol className="mt-3 grid gap-3 text-sm text-muted sm:grid-cols-2">
          <li><span className="text-text">1. Rules.</span> The AI suggests how the written rules fit the Lab&apos;s building blocks. You check them and confirm.</li>
          <li><span className="text-text">2. Past prices.</span> Daily, 4-hour or 1-hour candles, or your own CSV file. Saved, so a repeat test is free.</li>
          <li><span className="text-text">3. Fair trades.</span> Signals at a candle&apos;s close, trades at the next open. Spread, fees and slippage come off every trade.</li>
          <li><span className="text-text">4. Four checks.</span> {c ? <>At least {c.min_trades} trades and ${c.profit_factor.toFixed(2)} won per $1 lost; still in profit after costs; profit on the unseen last {c.oos_share_pct}%; profit in {c.wf_pass} of {c.wf_pieces} walk-forward pieces. Plus {c.mc_runs.toLocaleString()} random re-runs.</> : "Backtest, costs, unseen data and walk-forward."}</li>
        </ol>
        <p className="mt-3 flex gap-2 text-xs leading-relaxed text-faint"><Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
          Good results on past prices don&apos;t promise future profit. Only a test with the verdict Passed can be switched on (Trading page) to suggest trades, and every idea still passes the safety checks. Every test is kept, so retries stay visible.</p>
      </section>

      <div className="mt-8 flex gap-1 border-b border-line-soft" role="tablist">
        {([["strategies", "Strategies"], ["tests", "All tests"]] as [Tab, string][]).map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t ? "border-accent text-text" : "border-transparent text-muted hover:text-text"}`}>{label}</button>
        ))}
      </div>

      <div className="mt-5">
        {err && <p className="mb-3 text-sm text-down">{err}</p>}
        {tab === "strategies" && (rows === null ? <p className="text-sm text-muted">Loading strategies…</p> :
          rows.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-line p-8 text-center">
              <BookOpen className="mx-auto h-6 w-6 text-faint" />
              <p className="mt-3 text-sm text-muted">No strategies yet. Add a video, PDF or your own notes in the <Link href="/app/academy" className="text-accent hover:underline">Academy</Link>. Strategies found there appear here.</p>
            </div>
          ) : (
            <div className="space-y-6">
              <ul className="space-y-3">
                {ready.map((s) => (
                  <li key={s.id}>
                    <Link href={`/app/strategy/${s.id}`} className="flex items-center gap-3 rounded-xl border border-line bg-panel p-3 hover:border-faint sm:p-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-medium">{s.name}</span>
                          {s.latest && !s.latest.stale && <VerdictPill v={s.latest.verdict} small />}
                          {s.latest?.stale && <span className="rounded-full border border-warn/30 bg-warn/10 px-2 py-0.5 text-[11px] text-warn">Rules changed: test again</span>}
                        </div>
                        <p className="mt-1 text-xs text-faint">From {s.source_title} · {s.rules_state ? RULES_STATE[s.rules_state] : "Rules not turned into a test yet"} · {s.runs} {s.runs === 1 ? "test" : "tests"}</p>
                        {s.latest && <div className="mt-2"><GateList gates={s.latest.gates} compact /></div>}
                      </div>
                      <ChevronRight className="h-4 w-4 shrink-0 text-faint" />
                    </Link>
                  </li>
                ))}
              </ul>
              {ready.length === 0 && <p className="text-sm text-muted">None of your strategies has all its core rules written down yet.</p>}
              {notReady.length > 0 && (
                <div>
                  <h2 className="text-sm font-semibold">Missing core rules</h2>
                  <p className="mt-1 text-xs text-faint">Fill in the market, timeframe, entry, exit, stop-loss and sizing in the Academy first.</p>
                  <ul className="mt-2 space-y-2">
                    {notReady.map((s) => (
                      <li key={s.id} className="flex items-center justify-between gap-3 rounded-xl border border-line-soft bg-panel-2/40 px-3 py-2.5 text-sm">
                        <span className="min-w-0 truncate text-muted">{s.name} <span className="text-faint">· {s.completeness_pct}% written</span></span>
                        <Link href={`/app/academy/${s.source_id}#strategy-${s.id}`} className="shrink-0 text-xs text-accent hover:underline">Fill in</Link>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ))}
        {tab === "tests" && (runs === null ? <p className="text-sm text-muted">Loading tests…</p> :
          runs.length === 0 ? <p className="rounded-2xl border border-dashed border-line p-8 text-center text-sm text-muted">No tests yet. Pick a strategy to test it.</p> :
          <ul className="space-y-3">{runs.map((r) => <RunRow key={r.id} r={r} />)}</ul>)}
      </div>
    </div>
  );
}
