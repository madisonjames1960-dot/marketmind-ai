export type Check = { key: string; label: string; passed: boolean; detail: string };
export type Proposal = {
  id: string; account_id: string; account: string | null; symbol: string; side: "buy" | "sell"; entry_price: number; stop_loss: number;
  take_profit: number; risk_pct: number; risk_amount: number | null; quantity: number | null; source: "user" | "ai" | "strategy";
  reason: string; confidence: number | null; status: string; created_at: string; expires_at: string; decided_by: string | null;
  reward_risk: number | null; problem?: string | null; risk_check: { approved: boolean; needs_user_approval: boolean; checks: Check[]; failed: string[] };
};
export type Position = {
  id: string; account: string; account_id: string; environment: "demo" | "live"; symbol: string; broker_symbol: string | null; side: "buy" | "sell";
  quantity: number; entry_price: number; stop_loss: number; take_profit: number | null; stop_verified: boolean; status: string; currency: string;
  opened_at: string; open_pl: number | null; closed_at: string | null; exit_price: number | null; pnl: number | null; close_reason: string | null;
};
export type TradingAccount = { id: string; label: string; provider: string; environment: "demo" | "live"; access_mode: string; status: string; can_trade: boolean };
export type Overview = {
  mode: string; paused: boolean; paused_reason: string | null; watchdog_age_s: number | null; watchdog_ok: boolean;
  losses: { today: number; week: number; live_today: number }; accounts: TradingAccount[]; proposals: Proposal[];
  open_positions: Position[]; closed_positions: Position[];
  orders: { id: string; account: string; action: string; status: string; error: string | null; created_at: string }[];
};

export const MODE_LABEL: Record<string, string> = { research: "Research Only", paper: "Paper Trading", approval: "Approval-Based", autonomous: "Fully Autonomous" };
export const ACCESS_LABEL: Record<string, string> = { read_only: "Read-only", paper: "Paper", demo_trading: "Demo trading on", live_trading: "REAL-MONEY trading on" };
export const STATUS_TEXT: Record<string, string> = {
  checking: "Checking", rejected: "Blocked by risk engine", awaiting_approval: "Waiting for you", approved: "Approved", sent: "Sent",
  filled: "Placed", failed: "Failed", cancelled: "Cancelled", expired: "Expired",
};
export const SOURCE_TEXT = { user: "You", ai: "AI analyst", strategy: "Strategy" } as const;
