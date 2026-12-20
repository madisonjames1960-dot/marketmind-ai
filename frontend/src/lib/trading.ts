export type Money = "paper" | "demo" | "real";

export type Check = { key: string; label: string; ok: boolean; detail: string };

export type CheckResult = {
  passed: boolean; checks: Check[]; failed: string[]; notes: string[]; money: Money; costs_pct: number;
  size: { risk_amount: number | null; units: number | null; notional: number | null; currency: string;
    risk_pct_of_account: number | null; reward_risk: number };
  price: { price: number | null; age_minutes: number | null; source: string | null; market_open: boolean | null };
};

export type Idea = {
  id: string; account_id: string; account: string | null; money: Money | null; symbol: string; market: string; side: "buy" | "sell";
  entry_price: number; stop_loss: number; take_profit: number; risk_pct: number; risk_amount: number | null; quantity: number | null;
  currency: string; source: "you" | "ai" | "strategy" | "mind"; reason: string;
  status: "blocked" | "waiting" | "approved" | "placed" | "failed" | "rejected" | "expired";
  checks: Check[]; failed: string[]; notes: string[]; reward_risk: number | null; created_at: string; expires_at: string;
  decided_at: string | null; decided_by: string | null;
};

export type Trade = {
  id: string; proposal_id: string; account_id: string; account: string | null; money: Money; provider: string; symbol: string;
  market: string; broker_symbol: string | null; side: "buy" | "sell"; quantity: number | null; lots: number | null;
  entry_price: number | null; stop_loss: number; take_profit: number; risk_amount: number | null; currency: string;
  status: "opening" | "open" | "closing" | "closed" | "failed"; stop_confirmed: boolean; opened_at: string | null;
  closed_at: string | null; exit_price: number | null; close_reason: string | null; close_reason_text: string | null;
  pnl: number | null; costs: number | null; last_price: number | null; open_pl: number | null; last_checked_at: string | null;
};

export type TradingAccount = {
  id: string; label: string; provider: string; provider_name: string; environment: "demo" | "live"; money: Money;
  access_mode: "read_only" | "paper" | "demo_trading" | "live_trading"; status: string; live_unlocked: boolean;
  equity: number | null; spendable: number | null; currency: string; fresh: boolean; can_trade_now: boolean;
  key_allows_trading: boolean; open_trades: number;
};

export type Overview = {
  mode: "research" | "paper" | "approval" | "autonomous"; emergency_stop: boolean; emergency_reason: string | null;
  emergency_at: string | null;
  watcher: { online: boolean; last_seen: string | null; minutes_ago: number | null; has_connector: boolean };
  limits: { risk_per_trade_pct: number; daily_loss_limit_pct: number; weekly_loss_limit_pct: number; max_positions: number;
    leverage: boolean; live_max_risk_usd: number; live_daily_loss_usd: number; real_today_usd: number;
    max_drawdown_pct: number; max_losing_streak: number; losing_streak_pause_hours: number; max_open_risk_pct: number };
  accounts: TradingAccount[]; waiting: Idea[]; recent_ideas: Idea[]; open: Trade[]; closed: Trade[];
  finished_trades: Record<Money, number>; markets: { symbol: string; name: string; class: string }[]; live_confirm_text: string;
};

export type JournalEntry = {
  id: number; at: string; kind: string; kind_label: string; money: Money | null; summary: string; account: string | null;
  proposal_id: string | null; position_id: string | null;
};

export const MODE_LABEL: Record<Overview["mode"], string> = {
  research: "Research Only", paper: "Paper Trading", approval: "Approval-Based", autonomous: "Fully Autonomous",
};

export const MONEY_LABEL: Record<Money, string> = { paper: "Paper", demo: "Demo", real: "Real money" };

export function moneyTone(m: Money | null | undefined): string {
  return m === "real" ? "border-down/40 bg-down/10 text-down" : m === "demo" ? "border-warn/30 bg-warn/10 text-warn" : "border-line bg-panel-2 text-muted";
}

export const SOURCE_LABEL: Record<Idea["source"], string> = { you: "You", ai: "AI Analyst", strategy: "Strategy", mind: "Market Mind" };
