"use client";
import { useState } from "react";
import { Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import type { Condition, Group, Operand, Part, Rules, RulesVersion } from "@/lib/lab";

const IND: Record<string, string> = {
  close: "Close price", open: "Open price", high: "High", low: "Low", sma: "Simple average (SMA)", ema: "Exponential average (EMA)",
  rsi: "RSI", atr: "ATR", adx: "ADX", macd: "MACD line", macd_signal: "MACD signal", macd_hist: "MACD histogram",
  bb_upper: "Upper Bollinger Band", bb_middle: "Middle Bollinger Band", bb_lower: "Lower Bollinger Band",
  highest: "Highest", lowest: "Lowest", stoch_k: "Stochastic %K", stoch_d: "Stochastic %D", hour: "Hour (UTC)", weekday: "Weekday (0 = Mon)",
  plus_di: "+DI (buying pressure)", minus_di: "−DI (selling pressure)", bb_width: "Bollinger Band width (%)", atr_pct: "ATR as % of price",
  roc: "% change", range_pos: "Position in range (0–100)", zscore: "Distance from average (std devs)", atr_rank: "Volatility rank (0–100)",
  bbw_rank: "Squeeze rank (0–100)",
};
const SETTING: Record<string, string> = { period: "length", fast: "fast", slow: "slow", signal: "signal", mult: "× width", smooth: "smoothing", lookback: "compared with", shift: "candles ago" };
const OPS: [string, string][] = [["gt", "is above"], ["lt", "is below"], ["gte", "is at or above"], ["lte", "is at or below"], ["crosses_above", "crosses above"], ["crosses_below", "crosses below"]];
const STOPS: Record<string, string[]> = { atr: ["period", "mult"], percent: ["value"], pips: ["value"], swing: ["lookback"] };
const TARGETS: Record<string, string[]> = { r_multiple: ["value"], atr: ["period", "mult"], percent: ["value"], pips: ["value"], none: [] };
const TYPE_LABEL: Record<string, string> = { atr: "ATR distance", percent: "Percent", pips: "Pips", swing: "Recent swing low/high", r_multiple: "Times the stop distance (R)", none: "No fixed target" };
const FIELD_LABEL: Record<string, string> = { period: "ATR length", mult: "× ATR", value: "amount", lookback: "candles to look back" };

const inputCls = "num w-20 rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm outline-none focus:border-accent";

function Num({ value, onChange, label, step = "any" }: { value: number | undefined; onChange: (v: number) => void; label: string; step?: string }) {
  return (
    <label className="inline-flex items-center gap-1.5 text-xs text-muted">
      <span>{label}</span>
      <input type="number" inputMode="decimal" step={step} value={value ?? ""} aria-label={label}
        onChange={(e) => onChange(e.target.value === "" ? NaN : Number(e.target.value))} className={inputCls} />
    </label>
  );
}

function OperandEdit({ o, set }: { o: Operand; set: (o: Operand) => void }) {
  if (o.ind === undefined) return <Num label="number" value={o.value} onChange={(v) => set({ ...o, value: v })} />;
  const keys = (["period", "fast", "slow", "signal", "mult", "smooth", "lookback"] as const).filter((k) => o[k] !== undefined);
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span className="text-sm">{IND[o.ind] ?? o.ind}{o.of && o.of !== "close" ? ` of ${o.of}` : ""}</span>
      {keys.map((k) => <Num key={k} label={SETTING[k]} value={o[k]} step={k === "mult" ? "0.1" : "1"} onChange={(v) => set({ ...o, [k]: v })} />)}
      {(o.shift ?? 0) > 0 && <Num label={SETTING.shift} value={o.shift} step="1" onChange={(v) => set({ ...o, shift: v })} />}
    </span>
  );
}

function GroupEdit({ title, g, set }: { title: string; g: Group; set: (g: Group) => void }) {
  if (!g) return null;
  const edit = (kind: "all" | "any", i: number, c: Condition) => set({ ...g, [kind]: g[kind].map((x, j) => (j === i ? c : x)) });
  const remove = (kind: "all" | "any", i: number) => {
    const next = { ...g, [kind]: g[kind].filter((_, j) => j !== i) };
    set(next.all.length + next.any.length ? next : null);
  };
  const rows = (kind: "all" | "any") => g[kind].map((c, i) => (
    <li key={`${kind}${i}`} className="rounded-xl border border-line-soft bg-panel-2/40 p-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <OperandEdit o={c.left} set={(o) => edit(kind, i, { ...c, left: o })} />
        <select value={c.op} onChange={(e) => edit(kind, i, { ...c, op: e.target.value })} aria-label="Comparison"
          className="rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm outline-none focus:border-accent">
          {OPS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <OperandEdit o={c.right} set={(o) => edit(kind, i, { ...c, right: o })} />
        <button type="button" onClick={() => remove(kind, i)} aria-label="Remove this condition" className="ml-auto rounded-lg p-1.5 text-faint hover:text-down">
          <Trash2 className="h-4 w-4" /></button>
      </div>
    </li>
  ));
  return (
    <div>
      <p className="text-[11px] uppercase tracking-wide text-faint">{title}</p>
      {g.all.length > 0 && <ul className="mt-1.5 space-y-1.5">{rows("all")}</ul>}
      {g.any.length > 0 && <><p className="mt-2 text-xs text-muted">…and at least one of:</p><ul className="mt-1.5 space-y-1.5">{rows("any")}</ul></>}
    </div>
  );
}

function PartEdit({ title, p, types, set, allowNone = false }: { title: string; p: Part; types: Record<string, string[]>; set: (p: Part) => void; allowNone?: boolean }) {
  const type = p?.type ?? "off";
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-full text-[11px] uppercase tracking-wide text-faint sm:w-28 sm:normal-case sm:tracking-normal sm:text-xs sm:text-muted">{title}</span>
      <select value={type} aria-label={`${title} type`} onChange={(e) => {
        const t = e.target.value;
        if (t === "off") return set(null);
        const defaults: Record<string, number> = { period: 14, mult: 2, value: t === "r_multiple" ? 2 : t === "pips" ? 30 : 2, lookback: 10 };
        set({ type: t, ...Object.fromEntries(types[t].map((k) => [k, (p as unknown as Record<string, number> | null)?.[k] ?? defaults[k]])) });
      }} className="rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm outline-none focus:border-accent">
        {allowNone && <option value="off">Off</option>}
        {Object.keys(types).map((t) => <option key={t} value={t}>{TYPE_LABEL[t]}</option>)}
      </select>
      {p && types[p.type]?.map((k) => (
        <Num key={k} label={k === "value" ? (p.type === "r_multiple" ? "× stop" : p.type === "pips" ? "pips" : "%") : FIELD_LABEL[k]}
          value={(p as unknown as Record<string, number>)[k]} step={k === "period" || k === "lookback" ? "1" : "0.1"} onChange={(v) => set({ ...p, [k]: v })} />
      ))}
    </div>
  );
}

export function RulesEditor({ specId, version, onSaved, onCancel }: { specId: string; version: RulesVersion; onSaved: (r: RulesVersion) => void; onCancel: () => void }) {
  const [rules, setRules] = useState<Rules>(() => JSON.parse(JSON.stringify(version.rules)));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = <K extends keyof Rules>(k: K, v: Rules[K]) => setRules({ ...rules, [k]: v });

  async function save() {
    setBusy(true); setErr("");
    try { onSaved(await api<RulesVersion>(`/lab/strategies/${specId}/rules`, { method: "PUT", body: { rules } })); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-4">
      <label className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">Direction</span>
        <select value={rules.direction} onChange={(e) => set("direction", e.target.value as Rules["direction"])}
          className="rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm outline-none focus:border-accent">
          <option value="long" disabled={!rules.entry_long}>Buy only</option>
          <option value="short" disabled={!rules.entry_short}>Sell (short) only</option>
          <option value="both" disabled={!rules.entry_long || !rules.entry_short}>Buy and sell</option>
        </select>
      </label>
      {rules.direction !== "short" && <GroupEdit title="Buy when" g={rules.entry_long} set={(g) => set("entry_long", g)} />}
      {rules.direction !== "long" && <GroupEdit title="Sell (short) when" g={rules.entry_short} set={(g) => set("entry_short", g)} />}
      {rules.direction !== "short" && <GroupEdit title="Close a buy early when" g={rules.exit_long} set={(g) => set("exit_long", g)} />}
      {rules.direction !== "long" && <GroupEdit title="Close a sell early when" g={rules.exit_short} set={(g) => set("exit_short", g)} />}
      <div className="space-y-2.5 rounded-xl border border-line-soft p-3">
        <PartEdit title="Stop-loss" p={rules.stop} types={STOPS} set={(p) => p && set("stop", p)} />
        <PartEdit title="Take profit" p={rules.target} types={TARGETS} set={(p) => p && set("target", p)} />
        <PartEdit title="Trailing stop" p={rules.trailing} types={{ atr: ["period", "mult"], percent: ["value"] }} set={(p) => set("trailing", p)} allowNone />
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-full text-[11px] uppercase tracking-wide text-faint sm:w-28 sm:normal-case sm:tracking-normal sm:text-xs sm:text-muted">Time limit</span>
          <Num label="close after (candles, empty = none)" value={rules.max_bars ?? undefined} step="1"
            onChange={(v) => set("max_bars", Number.isNaN(v) || v <= 0 ? null : v)} />
        </div>
      </div>
      <p className="text-xs text-faint">To change which indicators are used, ask the AI again with a note instead. Code checks every number before saving.</p>
      {err && <p role="alert" className="text-sm text-down">{err}</p>}
      <div className="flex flex-wrap gap-2">
        <button onClick={save} disabled={busy} className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-60">{busy ? "Saving…" : "Save my version"}</button>
        <button onClick={onCancel} className="rounded-xl border border-line px-4 py-2 text-sm hover:border-faint">Cancel</button>
      </div>
    </div>
  );
}
