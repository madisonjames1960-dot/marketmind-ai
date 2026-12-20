"use client";
import { useEffect, useRef } from "react";
import { api, ApiError } from "@/lib/api";
import type { Gate } from "@/lib/academy";

export type Costs = { spread_pct: number; fee_pct: number; slippage_pct: number; overnight_pct: number };
export type MinSize = { kind: "units" | "money"; value: number; label: string };
export type LabMarket = {
  symbol: string; name: string; asset_class: string; class_label: string; source: string; costs: Costs; min_size: MinSize; timeframes: string[];
};
export type LabStatus = {
  ai_connected: boolean; twelvedata_connected: boolean; markets: LabMarket[]; timeframes: Record<string, string>;
  defaults: { start_money: number; risk_pct: number; max_leverage: number }; risk_limit_pct: number; leverage_enabled: boolean;
  checks: { min_trades: number; profit_factor: number; oos_share_pct: number; oos_min_trades: number; wf_pieces: number; wf_pass: number; mc_runs: number };
  csv_files: { id: string; title: string; has_original: boolean; rows: number | null }[];
};

export type LabGateKey = "backtest" | "costs" | "out_of_sample" | "walk_forward";
export type LabGate = { status: "passed" | "not_passed"; note: string };

export type LabStrategyRow = {
  id: string; name: string; source_title: string; source_id: string; completeness_pct: number; rules_complete: boolean;
  rules_state: null | "none_testable" | "confirmed" | "to_check"; runs: number;
  latest: null | { run_id: string; gates: Record<LabGateKey, LabGate>; market: string; timeframe: string; date: string; stale: boolean; verdict: Verdict };
};

export type Operand = { ind?: string; value?: number; period?: number; of?: string; shift?: number; fast?: number; slow?: number; signal?: number; mult?: number; smooth?: number; lookback?: number };
export type Condition = { left: Operand; op: string; right: Operand };
export type Group = { all: Condition[]; any: Condition[] } | null;
export type Part = { type: string; period?: number; mult?: number; value?: number; lookback?: number } | null;
export type Rules = {
  direction: "long" | "short" | "both"; entry_long: Group; entry_short: Group; exit_long: Group; exit_short: Group;
  stop: NonNullable<Part>; target: NonNullable<Part>; trailing: Part; max_bars: number | null;
};
export type Plain = {
  direction: string; buy_when: string[]; sell_short_when: string[]; exit_buy_when: string[]; exit_short_when: string[];
  stop_loss: string; take_profit: string; trailing: string | null; time_limit: string | null; timing: string;
};
export type RulesVersion = {
  id: string; version: number; rules: Rules | null; plain: Plain | null; untestable: { part: string; text: string; why: string }[];
  assumptions: string[]; suggested: { markets?: string[]; timeframe?: string | null }; made_by: "ai" | "you"; note: string | null;
  confirmed: boolean; confirmed_at: string | null; created_at: string; form_changed_since: boolean; tunable: string[];
};

export type Verdict = "passed" | "mixed" | "failed" | "too_few_trades" | null;
export type RunSummary = {
  id: string; spec_id: string | null; strategy_name: string; symbol: string; market: string; timeframe: string; timeframe_label: string;
  status: "queued" | "loading" | "testing" | "done" | "failed"; step: string | null; progress: number; error: string | null;
  verdict: Verdict; verdict_text: string | null; gates: Record<LabGateKey, LabGate> | null; trades: number | null; return_pct: number | null;
  start_money: number; rules_version: number; created_at: string; finished_at: string | null; wait_seconds?: number; busy?: boolean;
};

export type StrategyDetail = {
  id: string; name: string; source_title: string | null; source_id: string; fields: Record<string, string | null>; labels: Record<string, string>;
  where: string | null; claimed_results: string | null; rules_complete: boolean; gates: Gate[]; status: string; can_trade: false;
  rules: RulesVersion | null; rules_versions: number; runs: RunSummary[];
};

export type Stats = {
  trades: number; wins: number; losses: number; net_profit: number; return_pct: number; win_rate_pct: number | null;
  profit_factor: number | null; expectancy_r: number | null; avg_win_r: number | null; avg_loss_r: number | null;
  max_drawdown_pct: number; longest_losing_streak: number; avg_bars_held: number | null; return_without_costs_pct: number; costs_paid: number;
};
export type Trade = {
  entry_time: string; exit_time: string; side: "buy" | "sell"; entry: number; exit: number; stop: number; target: number | null;
  units: number; risk_pct: number; gross_r: number; cost_r: number; net_r: number; pnl: number; equity: number; reason: string; bars: number; nights: number;
};
export type Results = {
  summary: Stats; in_sample: Stats; out_of_sample: Stats; out_of_sample_from: string | null; double_cost_return_pct: number;
  buy_and_hold_pct: number; trades_per_year: number; years: number; exit_reasons: Record<string, number>;
  skipped: { too_small: number; bad_stop: number; both_signals: number; no_indicator: number };
  walk_forward: {
    windows: { piece: number; from: string; to: string; settings: Record<string, number | boolean>; trades: number; return_pct: number; net_r: number; profitable: boolean }[];
    combined: Stats; profitable_windows: number; settings_tried: number; tuned: string[]; passed: boolean;
  };
  monte_carlo: null | {
    runs: number; return_pct: { worst_5: number; middle: number; best_5: number }; max_drawdown_pct: { middle: number; bad_5: number };
    losing_streak: { middle: number; bad_5: number }; chance_of_loss_pct: number; chance_drop_5_pct: number; chance_drop_10_pct: number;
    histogram: { from: number; width: number; counts: number[] };
  };
  gates: Record<LabGateKey, LabGate>; verdict: { code: Verdict; text: string }; warnings: string[];
  equity_curve: { t: string; v: number }[]; trades: Trade[]; trades_total: number;
  data: { candles: number; from: string; to: string; tested_from: string; warmup_candles: number };
};
export type RunDetail = RunSummary & {
  settings: Costs & {
    start_money: number; risk_pct: number; normal_costs: Costs; costs_ok: boolean; min_kind: string; min_value: number; min_label: string;
    max_leverage: number; date_from: string | null; date_to: string | null; rules: Rules; rules_version: number; rules_made_by: string;
    untestable: { part: string; text: string; why: string }[]; assumptions: string[]; currency: string; csv?: { rows: number; timeframe: string; from: string; to: string; bad_rows: number };
  };
  rules_plain: Plain | null; results: Results | null; tests_of_this_strategy: number | null; disclaimer: string;
};

export const GATE_LABELS: Record<LabGateKey, string> = {
  backtest: "Backtest on past data", costs: "Includes real fees, spreads and slippage",
  out_of_sample: "Unseen data (the last 30%)", walk_forward: "Walk-forward test",
};
export const GATE_ORDER: LabGateKey[] = ["backtest", "costs", "out_of_sample", "walk_forward"];

export const VERDICT: Record<string, { label: string; tone: "up" | "warn" | "down" | "muted" }> = {
  passed: { label: "Passed the lab checks", tone: "up" }, mixed: { label: "Mixed", tone: "warn" },
  failed: { label: "Failed", tone: "down" }, too_few_trades: { label: "Too few trades", tone: "muted" },
};

export const ACTIVE_RUN = ["queued", "loading", "testing"];

export function money(n: number | null | undefined, digits = 2) {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  const sign = n < 0 ? "−" : "";
  return `${sign}$${Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}
export function pct(n: number | null | undefined, signed = true) {
  if (n === null || n === undefined) return "—";
  const s = `${Math.abs(n).toFixed(2)}%`;
  return signed ? (n > 0 ? `+${s}` : n < 0 ? `−${s}` : s) : s;
}
export function r(n: number | null | undefined) {
  if (n === null || n === undefined) return "—";
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(2)}R`;
}
export function shortDate(iso: string | null | undefined, withTime = false) {
  if (!iso) return "—";
  const d = new Date(iso);
  return withTime
    ? d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC"
    : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}
export function price(n: number) {
  const a = Math.abs(n);
  return n.toLocaleString(undefined, { maximumFractionDigits: a >= 1000 ? 2 : a >= 10 ? 3 : 5 });
}

const sleep = (ms: number) => new Promise((res) => setTimeout(res, ms));

/** Keeps one test moving while the page is open. Each call does one small step on the server. */
export function useRunDriver(run: RunSummary | null, onUpdate: (r: RunSummary) => void) {
  const alive = useRef(true);
  const busy = useRef<string | null>(null);
  const update = useRef(onUpdate);
  update.current = onUpdate;
  useEffect(() => () => { alive.current = false; }, []);
  useEffect(() => {
    alive.current = true;
    if (!run || !ACTIVE_RUN.includes(run.status) || busy.current === run.id) return;
    busy.current = run.id;
    (async () => {
      let failures = 0;
      try {
        while (alive.current) {
          let out: RunSummary;
          try {
            out = await api<RunSummary>(`/lab/runs/${run.id}/process`, { method: "POST" });
            failures = 0;
          } catch (e) {
            if ((e as ApiError).status === 404) break;
            failures += 1;
            if (failures >= 4) break;
            await sleep(5000);
            continue;
          }
          update.current(out);
          if (!ACTIVE_RUN.includes(out.status)) break;
          if (out.wait_seconds) await sleep(out.wait_seconds * 1000);
        }
      } finally {
        busy.current = null;
      }
    })();
  }, [run]);
}
