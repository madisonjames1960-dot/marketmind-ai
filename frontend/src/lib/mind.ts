"use client";
import { useEffect, useRef } from "react";
import { api, type ApiError } from "@/lib/api";

export type MindSummary = {
  id: string; symbol: string; market: string; timeframe: string; timeframe_label: string;
  status: "queued" | "loading" | "testing" | "done" | "failed"; step: string | null; progress: number; error: string | null;
  verdict: VerdictCode | null; verdict_text: string | null; live_allowed: boolean; trades: number | null; total_r: number | null;
  created_at: string; finished_at: string | null; wait_seconds?: number;
};
export type VerdictCode = "proven" | "not_better" | "no_edge" | "too_few_trades";
export const VERDICT_LABEL: Record<VerdictCode, { label: string; tone: "up" | "warn" | "down" | "muted" }> = {
  proven: { label: "Proven", tone: "up" }, not_better: { label: "Not better", tone: "warn" },
  no_edge: { label: "No edge", tone: "down" }, too_few_trades: { label: "Too few trades", tone: "muted" },
};
export const ACTIVE = ["queued", "loading", "testing"];

export type GridRow = { symbol: string; market: string; timeframe: string; timeframe_label: string; latest: MindSummary | null; usable: boolean; why: string };
export type LibItem = { key: string; id?: string; family: string; name: string; version: number; idea: string; designed_for: string[];
  plain: { direction: string; buy_when: string[]; sell_short_when: string[]; exit_buy_when: string[]; exit_short_when: string[];
    stop_loss: string; take_profit: string; trailing: string | null; time_limit: string | null; timing: string } };
export type Activation = { id: string; symbol: string; market: string; timeframe: string; account: string; money: string | null; last_note: string | null; last_scan_at: string | null };
export type MindStatus = {
  twelvedata_connected: boolean; markets: { symbol: string; name: string; asset_class: string; long_only: boolean }[];
  timeframes: Record<string, string>; grid: GridRow[]; types: Record<string, string>; library: LibItem[];
  lab_tests: { id: string; name: string; symbol: string; timeframe: string; verdict: string | null }[];
  activations: Activation[]; accounts: { id: string; label: string; provider: string; money: string; can_trade_now: boolean }[];
  rules: { min_trades: number; min_expectancy_r: number; profit_factor: number; confidence_level_pct: number; recent: number;
    min_confidence_pct: number; full_size_confidence_pct: number; wf_pieces: number; wf_good_pieces: number; min_test_trades: number;
    max_age_days: number; update_gap_hours: number };
  risk_pct: number; start_money: number;
};

export type CellStats = { trades: number; mean_r?: number; total_r?: number; profit_factor?: number | null; win_rate_pct?: number;
  lower_r?: number | null; max_drawdown_r?: number; recent_mean_r?: number; avg_cost_r?: number; config?: string;
  return_pct?: number; total_r_double_costs?: number };
export type Candidate = { key: string; name: string; ok: boolean; reasons: string[]; suitability: number; stats: CellStats };
export type Results = {
  candles: number; first_candle: string; last_candle: string; usable_from: string; test_from: string; configs: number; strategies: number;
  adaptive: CellStats & { good_pieces: number; placeable_pct: number | null; half_size_trades: number };
  baselines: (CellStats & { key: string; name: string; note: string })[];
  by_strategy: (CellStats & { key: string; name: string; family: string })[];
  hindsight_best: { key: string; name: string; total_r: number | null; note: string };
  pieces: { from: string; to: string; trades: number; total_r: number; rival: string | null; rival_trades: number; rival_total_r: number }[];
  verdict: { code: VerdictCode; text: string; checks: { label: string; ok: boolean; detail: string }[] };
  model: Record<string, { pick: string | null; with_trades: number; candidates: Candidate[]; always_no_trade?: string }>;
  matrix: { key: string; name: string; family: string; cells: Record<string, CellStats> }[];
  regime_share: Record<string, number>; regime_recent: Record<string, number>;
  regime_check: Record<string, { share_pct: number; candles: number; next_range_pct: number; went_with_trend_pct: number | null }>;
  library: { key: string; name: string; family: string; version: number; configs: { key: string; label: string }[] }[];
  live_allowed: boolean;
};
export type RunDetail = MindSummary & { settings: Record<string, unknown>; results: Results | null; types: Record<string, string> };

export type NowReading = {
  symbol: string; market: string; timeframe: string; candle: string | null; close: number | null; news: string[];
  reading: { regime: string | null; confidence: number; label?: string; direction?: string; volatility?: string; reason?: string;
    scores?: Record<string, number>; runner_up?: string; label_live?: string; reason_live?: string; news_override?: boolean };
  regime: string | null; study: { id: string; verdict: VerdictCode; verdict_text: string; finished_at: string; usable: boolean; why: string } | null;
  candidates: { key: string; name: string; ok: boolean; suitability: number; reasons: string[]; trades: number; mean_r: number | null; profit_factor: number | null }[];
  pick: string | null; pick_name: string | null; size_factor: number; signal?: string | null;
  decision: "idea" | "no_trade" | "no_signal"; decision_text: string; cached?: boolean;
};
export type Decision = { id: number; at: string; symbol: string; timeframe: string; candle: string | null; regime: string | null;
  regime_label: string | null; confidence: number | null; decision: string; summary: string; proposal_id: string | null };
export type Health = {
  markets: { symbol: string; market: string; timeframe: string; run_id: string; verdict: VerdictCode; live_allowed: boolean; age_days: number;
    drift_psi: number; regime_share: Record<string, number>; regime_recent: Record<string, number>;
    changes: { regime: string; kind: string; text: string }[]; flags: { level: string; text: string }[]; status: "ok" | "warn" | "bad";
    live: CellStats & { expected_mean_r?: number | null }; picks: Record<string, string> }[];
  strategies: { key: string; name: string; kind: "consistent" | "conditional"; places: string[]; regimes: string[]; text: string }[];
};

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Keeps calling /process while a study runs (it only moves forward while the page is open). */
export function useStudyDriver(run: MindSummary | null, onUpdate: (r: MindSummary) => void) {
  const alive = useRef(true);
  const busy = useRef<string | null>(null);
  const update = useRef(onUpdate);
  update.current = onUpdate;
  useEffect(() => () => { alive.current = false; }, []);
  useEffect(() => {
    alive.current = true;
    if (!run || !ACTIVE.includes(run.status) || busy.current === run.id) return;
    busy.current = run.id;
    (async () => {
      let failures = 0;
      try {
        while (alive.current) {
          let out: MindSummary;
          try {
            out = await api<MindSummary>(`/mind/runs/${run.id}/process`, { method: "POST" });
            failures = 0;
          } catch (e) {
            if ((e as ApiError).status === 404) break;
            failures += 1;
            if (failures >= 4) break;
            await sleep(5000);
            continue;
          }
          update.current(out);
          if (!ACTIVE.includes(out.status)) break;
          if (out.wait_seconds) await sleep(out.wait_seconds * 1000);
        }
      } finally {
        busy.current = null;
      }
    })();
  }, [run]);
}

/** Wins ÷ losses as a person reads it: 99 is the cap the backend uses when there were no losing trades. */
export function PF(pf: number | null | undefined) {
  if (pf == null) return "—";
  return pf >= 99 ? "no losses" : String(pf);
}

export function R(n: number | null | undefined, digits = 2) {
  if (n === null || n === undefined) return "—";
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(digits)}R`;
}
export function ago(iso: string | null | undefined) {
  if (!iso) return "—";
  const h = (Date.now() - new Date(iso).getTime()) / 3600000;
  if (h < 1) return "just now";
  if (h < 48) return `${Math.round(h)} h ago`;
  return `${Math.round(h / 24)} days ago`;
}
