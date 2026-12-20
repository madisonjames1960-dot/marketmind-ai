"use client";
import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import { GATE_LABELS, GATE_ORDER, VERDICT, money, pct, shortDate, type LabGate, type LabGateKey, type Plain, type Results, type Verdict } from "@/lib/lab";

const TONE = {
  up: "border-up/30 bg-up/10 text-up", warn: "border-warn/30 bg-warn/10 text-warn", down: "border-down/30 bg-down/10 text-down",
  muted: "border-line bg-panel-2 text-muted",
};

export function VerdictPill({ v, small = false }: { v: Verdict; small?: boolean }) {
  if (!v) return null;
  const x = VERDICT[v];
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-1 ${small ? "text-[11px]" : "text-xs"} ${TONE[x.tone]}`}>{x.label}</span>;
}

export function GateIcon({ status }: { status?: string }) {
  if (status === "passed") return <CheckCircle2 className="h-4 w-4 text-up" aria-label="Passed" />;
  if (status === "not_passed") return <XCircle className="h-4 w-4 text-warn" aria-label="Not passed" />;
  return <CircleDashed className="h-4 w-4 text-faint" aria-label="Not tested" />;
}

export function GateList({ gates, compact = false }: { gates: Record<LabGateKey, LabGate> | null; compact?: boolean }) {
  if (!gates) return null;
  return (
    <ul className={compact ? "flex flex-wrap gap-x-3 gap-y-1" : "space-y-2.5"}>
      {GATE_ORDER.map((k) => (
        <li key={k} className={`flex items-start gap-2 ${compact ? "text-[11px] text-muted" : "text-sm"}`}>
          <span className="mt-0.5 shrink-0"><GateIcon status={gates[k]?.status} /></span>
          {compact ? <span>{GATE_LABELS[k].split(" (")[0]}</span> : (
            <span><span className={gates[k]?.status === "passed" ? "text-text" : "text-muted"}>{GATE_LABELS[k]}</span>
              <span className="block text-xs leading-relaxed text-faint">{gates[k]?.note}</span></span>
          )}
        </li>
      ))}
    </ul>
  );
}

export function RulesView({ plain }: { plain: Plain }) {
  const block = (title: string, lines: string[]) => lines.length ? (
    <div>
      <p className="text-[11px] uppercase tracking-wide text-faint">{title}</p>
      <ul className="mt-1 space-y-1">{lines.map((l, i) => <li key={i} className="text-sm leading-relaxed">{i > 0 && <span className="text-faint">and </span>}{l}</li>)}</ul>
    </div>
  ) : null;
  return (
    <div className="space-y-3">
      <p className="text-sm"><span className="text-muted">Direction: </span>{plain.direction}</p>
      {block("Buy when", plain.buy_when)}
      {block("Sell (short) when", plain.sell_short_when)}
      {block("Close a buy early when", plain.exit_buy_when)}
      {block("Close a sell early when", plain.exit_short_when)}
      <div className="space-y-1 text-sm">
        <p>{plain.stop_loss}</p><p>{plain.take_profit}</p>
        {plain.trailing && <p>{plain.trailing}</p>}{plain.time_limit && <p>{plain.time_limit}</p>}
      </div>
      <p className="text-xs text-faint">{plain.timing}</p>
    </div>
  );
}

/** Money over time, trade by trade, with the biggest drop shaded. */
export function MoneyChart({ points, start }: { points: { t: string; v: number }[]; start: number }) {
  if (points.length < 2) return <p className="text-sm text-muted">No trades, so there is no money line to show.</p>;
  const w = 640, h = 180, pad = 6;
  const vals = points.map((p) => p.v);
  const min = Math.min(...vals, start), max = Math.max(...vals, start), span = max - min || 1;
  const x = (i: number) => (i / (points.length - 1)) * w;
  const y = (v: number) => h - pad - ((v - min) / span) * (h - 2 * pad);
  const line = points.map((p, i) => `${x(i)},${y(p.v)}`).join(" ");
  const up = vals[vals.length - 1] >= start;
  let peak = -Infinity;
  const dd = points.map((p, i) => { peak = Math.max(peak, p.v); return `${x(i)},${y(peak)}`; }).join(" ");
  return (
    <figure>
      <svg viewBox={`0 0 ${w} ${h}`} className="h-44 w-full" preserveAspectRatio="none" role="img"
        aria-label={`Money went from ${money(start)} to ${money(vals[vals.length - 1])}`}>
        <line x1="0" x2={w} y1={y(start)} y2={y(start)} stroke="#5d6579" strokeDasharray="4 4" strokeWidth="1" vectorEffect="non-scaling-stroke" />
        <polygon points={`${dd} ${points.map((p, i) => `${x(points.length - 1 - i)},${y(points[points.length - 1 - i].v)}`).join(" ")}`} fill="#e5675c" fillOpacity=".12" />
        <polyline points={line} fill="none" stroke={up ? "#3fb68b" : "#e5675c"} strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
      <figcaption className="mt-1 flex justify-between text-[11px] text-faint">
        <span>{shortDate(points[0].t)}</span>
        <span className="hidden sm:inline">Dashed line: starting money · red shading: drops from the highest point</span>
        <span>{shortDate(points[points.length - 1].t)}</span>
      </figcaption>
      <p className="mt-1 text-[11px] text-faint sm:hidden">Dashed line: starting money. Red shading: drops from the highest point.</p>
    </figure>
  );
}

export function WalkForwardBars({ wf }: { wf: Results["walk_forward"] }) {
  const maxAbs = Math.max(1, ...wf.windows.map((w) => Math.abs(w.return_pct)));
  return (
    <div>
      <div className="grid grid-cols-6 gap-1.5" role="img" aria-label={`Made money in ${wf.profitable_windows} of 6 pieces`}>
        {wf.windows.map((w) => {
          const hgt = Math.max(4, (Math.abs(w.return_pct) / maxAbs) * 56);
          return (
            <div key={w.piece} className="flex flex-col items-center">
              <div className="relative h-28 w-full">
                <div className="absolute inset-x-0 top-1/2 border-t border-line" />
                <div className={`absolute inset-x-1 rounded ${w.return_pct >= 0 && w.profitable ? "bg-up/70" : "bg-down/70"}`}
                  style={w.return_pct >= 0 ? { bottom: "50%", height: hgt } : { top: "50%", height: hgt }} />
              </div>
              <span className={`num text-[11px] ${w.profitable ? "text-up" : "text-down"}`}>{pct(w.return_pct)}</span>
              <span className="num text-[10px] text-faint">{w.trades} trades</span>
            </div>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-faint">Pieces 3 to 8 of the data, oldest on the left. Each piece is tested with settings chosen only from the prices before it.</p>
    </div>
  );
}

export function MonteCarloChart({ mc }: { mc: NonNullable<Results["monte_carlo"]> }) {
  const counts = mc.histogram.counts, top = Math.max(...counts, 1);
  return (
    <div>
      <div className="flex h-24 items-end gap-0.5" role="img" aria-label={`Spread of results from ${mc.runs} random re-runs`}>
        {counts.map((c, i) => {
          const mid = mc.histogram.from + mc.histogram.width * (i + 0.5);
          return <div key={i} className={`flex-1 rounded-t ${mid < 0 ? "bg-down/60" : "bg-up/60"}`} style={{ height: `${(c / top) * 100}%` }} title={`${c} runs near ${pct(mid)}`} />;
        })}
      </div>
      <div className="mt-1 flex justify-between text-[11px] text-faint num">
        <span>{pct(mc.histogram.from)}</span><span>final result of each re-run</span>
        <span>{pct(mc.histogram.from + mc.histogram.width * counts.length)}</span>
      </div>
    </div>
  );
}

export function Stat({ label, value, tone, hint }: { label: string; value: string; tone?: "up" | "down" | "warn"; hint?: string }) {
  return (
    <div className="rounded-xl border border-line-soft bg-panel-2/60 p-3">
      <p className="text-[11px] text-faint">{label}</p>
      <p className={`num mt-1 text-base font-semibold ${tone === "up" ? "text-up" : tone === "down" ? "text-down" : tone === "warn" ? "text-warn" : ""}`}>{value}</p>
      {hint && <p className="mt-0.5 text-[11px] leading-snug text-faint">{hint}</p>}
    </div>
  );
}
