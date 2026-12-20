export type Provider = "paper" | "binance" | "bybit" | "okx" | "mt5";
export type Env = "demo" | "live";

export type Position = {
  symbol: string; side: "long" | "short"; quantity: number; entry_price: number | null; mark_price: number | null;
  unrealized_pl: number | null; leverage: number | null; stop_loss: number | null; take_profit: number | null; wallet?: string;
  ticket?: string; account?: string; account_id?: string; environment?: Env; currency?: string; notional_usd?: number | null;
};
export type Order = { id: string; symbol: string; side: string; type: string; quantity: number | null; price: number | null; stop_price: number | null; created_at: string | null };
export type Balance = { asset: string; free: number; locked: number; value: number | null; wallet: string };

export type Account = {
  id: string; provider: Provider; provider_name: string; label: string; environment: Env; access_mode: "read_only" | "paper" | "demo_trading" | "live_trading";
  status: "awaiting_credentials" | "awaiting_connector" | "connected" | "error" | "disabled";
  account_ref: string | null; currency: string | null; permissions: Record<string, boolean | null>; server: string | null;
  last_sync_at: string | null; last_error: string | null; warnings: string[]; stale: boolean; age_minutes: number | null;
  key_hint?: string | null;
  summary: null | { equity: number | null; available: number | null; margin_used: number | null; unrealized_pl: number | null;
    positions: number; open_orders: number; issues: string[]; taken_at: string };
  balances?: Balance[]; positions?: Position[]; open_orders?: Order[];
  checks?: { opened: string[]; closed: string[]; positions_without_stop: string[]; issues: string[] };
};

export type Portfolio = {
  currency: string; totals: { equity: number; available: number; unrealized_pl: number; margin_used: number };
  real_money_equity: number; paper_equity: number; demo_equity: number;
  accounts: Account[]; positions: Position[]; exposure: { asset: string; value_usd: number; share_pct: number }[];
  left_out_of_total: string[]; issues: string[]; note: string;
};

export type Trade = { account: string; symbol: string; side: string; quantity: number; price: number; fee: number | null;
  fee_currency: string | null; realized_pl: number | null; pl_currency: string | null; kind: string; executed_at: string };

export const STATUS: Record<Account["status"], { text: string; tone: "up" | "warn" | "down" | "faint" }> = {
  connected: { text: "Connected", tone: "up" },
  awaiting_credentials: { text: "Needs API key", tone: "warn" },
  awaiting_connector: { text: "Waiting for PC connector", tone: "warn" },
  error: { text: "Problem", tone: "down" },
  disabled: { text: "Paused", tone: "faint" },
};

export function money(v: number | null | undefined, cur = "USD", digits = 2): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const sign = v < 0 ? "-" : "";
  const n = Math.abs(v).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return cur === "USD" || cur === "USDT" || cur === "USDC" ? `${sign}$${n}${cur === "USD" ? "" : " " + cur}` : `${sign}${n} ${cur}`;
}

export function price(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const a = Math.abs(v);
  const d = a >= 1000 ? 2 : a >= 10 ? 3 : a >= 1 ? 4 : 6;
  return v.toLocaleString(undefined, { maximumFractionDigits: d });
}

export function ago(iso: string | null): string {
  if (!iso) return "never";
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
}

export const toneClass = { up: "text-up border-up/30 bg-up/10", warn: "text-warn border-warn/30 bg-warn/10",
  down: "text-down border-down/30 bg-down/10", faint: "text-faint border-line bg-panel-2" } as const;
