"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { money } from "@/lib/brokers";

type Source = { label: string; count: number; correct: number; hit_rate_pct: number | null; avg_move_in_called_direction_pct: number | null };
type Perf = {
  accuracy: { by_source: Record<string, Source>; calibration: { bucket: string; count: number; stated_pct: number; actual_pct: number; verdict: string }[];
    has_pending: boolean; note: string;
    recent: { source: string; symbol: string; bias: string; confidence: number | null; move_pct: number; correct: boolean; resolved_at: string }[] };
  strategies: { strategy_id: string; name: string; status: string; why: string; active_on: number; switched_off_now: boolean;
    real: { trades: number; win_rate_pct: number | null; expectancy_r: number | null; total_pnl: number };
    lab: { trades: number; win_rate_pct: number; expectancy_r: number; max_drawdown_pct: number } | null }[];
};
const HEALTH: Record<string, { label: string; tone: string }> = {
  healthy: { label: "Healthy", tone: "text-up border-up/30" }, watch: { label: "Watch", tone: "text-warn border-warn/30" },
  weakening: { label: "Weakening", tone: "text-down border-down/30" }, not_enough_trades: { label: "Not enough trades yet", tone: "text-faint border-line" },
};
const SRC: Record<string, string> = { weekly_pick: "Weekly pick", ai_idea: "AI idea", strategy_signal: "Strategy" };

export default function PerformancePage() {
  const [p, setP] = useState<Perf | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api<Perf>("/performance").then(setP).catch((e) => setErr(e.message)); }, []);
  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!p) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;
  const a = p.accuracy;
  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6 lg:py-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Performance</h1>
        <p className="mt-1 text-sm text-muted">Is MarketMind as good as it says? Every call is checked against the real price later — no grading its own homework.</p>
      </div>

      <section className="grid gap-3 sm:grid-cols-3">
        {Object.entries(a.by_source).map(([k, s]) => (
          <div key={k} className="rounded-2xl border border-line bg-panel p-4">
            <p className="text-xs text-faint">{s.label}</p>
            <p className="num mt-1 text-2xl font-semibold">{s.hit_rate_pct == null ? "—" : `${s.hit_rate_pct}%`}</p>
            <p className="text-xs text-faint">{s.count ? `${s.correct} of ${s.count} right · avg move ${s.avg_move_in_called_direction_pct}%` : "No finished calls yet"}</p>
          </div>
        ))}
      </section>
      {a.has_pending && <p className="text-xs text-faint">Some calls are still running; they are checked when their time is up.</p>}

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Confidence check</h2>
        <p className="mt-0.5 text-xs text-faint">When the AI or a strategy says 70% sure, it should be right about 70% of the time.</p>
        {a.calibration.length === 0 ? <p className="mt-3 text-sm text-muted">No finished AI ideas or strategy signals yet.</p> : (
          <table className="mt-3 w-full text-sm">
            <thead className="text-left text-xs text-faint"><tr><th className="pb-2 font-normal">Said</th><th className="pb-2 font-normal">Calls</th><th className="pb-2 font-normal">Actually right</th><th className="pb-2 font-normal">Verdict</th></tr></thead>
            <tbody>{a.calibration.map((c) => (
              <tr key={c.bucket} className="border-t border-line-soft"><td className="num py-2">{c.stated_pct}%</td><td className="num py-2">{c.count}</td><td className="num py-2">{c.actual_pct}%</td>
                <td className={`py-2 ${c.verdict === "over-confident" ? "text-down" : c.verdict === "about right" ? "text-up" : "text-muted"}`}>{c.verdict}</td></tr>
            ))}</tbody>
          </table>
        )}
        <p className="mt-3 text-xs text-faint">{a.note}</p>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Strategy health</h2>
        <p className="mt-0.5 text-xs text-faint">Real results (paper, demo and real) compared with each strategy&apos;s Lab test. A clearly weakening strategy is switched off automatically.</p>
        {p.strategies.length === 0 ? <p className="mt-3 text-sm text-muted">No strategy has been switched on yet. Do that on the <Link href="/app/trading" className="text-accent hover:underline">Trading</Link> page.</p> : (
          <ul className="mt-3 space-y-3">
            {p.strategies.map((s) => {
              const h = HEALTH[s.status];
              return (
                <li key={s.strategy_id} className="rounded-xl bg-panel-2 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-medium">{s.name}</p>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] ${h.tone}`}>{h.label}</span>
                  </div>
                  <p className="mt-1 text-sm text-muted">{s.why}{s.switched_off_now ? " It has been switched off." : ""}</p>
                  <dl className="mt-2 grid grid-cols-3 gap-2 text-xs">
                    <div><dt className="text-faint">Trades (real / Lab)</dt><dd className="num">{s.real.trades} / {s.lab?.trades ?? "—"}</dd></div>
                    <div><dt className="text-faint">Win rate</dt><dd className="num">{s.real.win_rate_pct ?? "—"}% / {s.lab?.win_rate_pct ?? "—"}%</dd></div>
                    <div><dt className="text-faint">Per trade</dt><dd className="num">{s.real.expectancy_r ?? "—"}R / {s.lab?.expectancy_r ?? "—"}R</dd></div>
                  </dl>
                  <p className="mt-1 text-xs text-faint">Total result {money(s.real.total_pnl)} · switched on for {s.active_on} account(s)</p>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {a.recent.length > 0 && (
        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="font-semibold">Latest checked calls</h2>
          <ul className="mt-2 divide-y divide-line-soft text-sm">
            {a.recent.map((r, i) => (
              <li key={i} className="flex items-center justify-between gap-3 py-2">
                <span className="flex items-center gap-2">{r.correct ? <CheckCircle2 className="h-4 w-4 text-up" /> : <XCircle className="h-4 w-4 text-down" />}
                  {r.symbol} <span className={r.bias === "long" ? "text-up" : "text-down"}>{r.bias === "long" ? "up" : "down"}</span>
                  <span className="text-xs text-faint">{SRC[r.source]}{r.confidence != null && r.source !== "weekly_pick" ? ` · said ${r.confidence}%` : ""}</span></span>
                <span className="num text-xs text-muted">{r.move_pct > 0 ? "+" : ""}{r.move_pct}%</span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
