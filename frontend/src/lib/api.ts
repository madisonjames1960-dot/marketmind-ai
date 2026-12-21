export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T = unknown>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method: options.method ?? "GET",
      credentials: "same-origin",
      headers: { "content-type": "application/json", "x-mm-client": "web" },
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your internet connection and try again.");
  }
  if (res.status === 204) return undefined as T;
  let data: { detail?: string } | null = null;
  try {
    data = await res.json();
  } catch {
    /* empty body */
  }
  if (!res.ok) {
    if (res.status === 502 || res.status === 503 || res.status === 504) {
      throw new ApiError(res.status, data?.detail ?? "The server is waking up or busy. Please try again in a few seconds.");
    }
    throw new ApiError(res.status, data?.detail ?? "Something went wrong. Please try again.");
  }
  return data as T;
}

export type User = { id: string; email: string; full_name: string; role: string; is_owner?: boolean; status?: string };

export type Mode = { label: string; unlocks_in_phase: number; available: boolean; description: string };

export type Settings = {
  full_name: string;
  email: string;
  timezone: string;
  base_currency: string;
  operating_mode: string;
  experience_level: string;
  answer_style: string;
  risk_per_trade_pct: number;
  daily_loss_limit_pct: number;
  weekly_loss_limit_pct: number;
  monthly_review_pct: number;
  max_positions: number;
  leverage_enabled: boolean;
  emergency_stop: boolean;
  live_max_risk_usd: number;
  live_daily_loss_usd: number;
  modes: Record<string, Mode>;
};

export type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  agent_code: string | null;
  agent_name: string | null;
  is_setup_mode: boolean;
  tool_calls: { name: string; args: Record<string, unknown>; ok: boolean; proposal_id?: string }[];
  created_at: string;
};

export type Conversation = { id: string; title: string; updated_at: string };
