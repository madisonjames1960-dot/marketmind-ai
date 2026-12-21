import { api } from "@/lib/api";

export type Size = {
  ready: boolean; text: string; too_small?: boolean; risk_pct?: number; risk_usd?: number; balance?: number;
  lots?: number; units?: number; trade_value_usd?: number; capped?: boolean;
};
export type Proof = {
  study_id?: string; verdict?: string; studied_at?: string | null;
  this_type?: { trades?: number | null; win_rate_pct?: number | null; mean_r?: number | null; profit_factor?: number | null };
  overall?: { trades?: number | null; total_r?: number | null; mean_r?: number | null; win_rate_pct?: number | null };
};
export type SignalItem = {
  id: string; symbol: string; market: string; timeframe: string; side: "buy" | "sell"; entry: number; stop_loss: number; take_profit: number;
  reward_risk: number | null; dont_enter_past: number; regime: string | null; regime_label: string | null; confidence: number | null;
  half_size: boolean; strategy: string; max_bars: number | null; reason: string; proof: Proof; created_at: string; take_by: string;
  can_take: boolean; status: string; status_text: string; result_r: number | null; exit_price: number | null; closed_at: string | null;
  my_answer: "took" | "skipped" | null; my_size: Size;
};
export type Record_ = { signals: number; finished: number; open: number; wins: number; losses: number; hit_rate_pct: number | null; total_r: number; avg_r: number | null };
export type WatchedMarket = { symbol: string; market: string; timeframe: string; proven: boolean; verdict: string | null; verdict_text: string | null;
  studied_at: string | null; now: string; checked_at: string | null };
export type SignalsPage = {
  signals_on: boolean; balance: number | null; risk_pct: number; alerts: boolean; current: SignalItem[]; recent: SignalItem[];
  record: Record_; my_record: Record_; markets: WatchedMarket[];
};

export const TF: Record<string, string> = { "1h": "1 hour", "4h": "4 hours", "1day": "daily" };

export function price(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  const a = Math.abs(v);
  return a >= 1000 ? v.toLocaleString(undefined, { maximumFractionDigits: 2 }) : a >= 10 ? v.toFixed(2) : v.toFixed(5).replace(/0+$/, "").replace(/\.$/, "");
}

export function timeLeft(iso: string): string {
  const ms = new Date(iso).getTime() - Date.now();
  if (ms <= 0) return "ran out";
  const h = Math.floor(ms / 3_600_000), m = Math.floor((ms % 3_600_000) / 60_000);
  return h > 0 ? `${h} h ${m} min left` : `${m} min left`;
}

// ---------------------------------------------------------------- phone / computer alerts (Web Push)

export type PushStatus = { ready: boolean; public_key: string | null; devices: number };

function keyBytes(b64: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export function pushSupported(): boolean {
  return typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration("/");
  return reg ? reg.pushManager.getSubscription() : null;
}

export async function turnOnPush(publicKey: string): Promise<void> {
  if (!pushSupported()) throw new Error("This browser can't show alerts. On iPhone, add MarketMind to your Home Screen first (Share → Add to Home Screen), then open it from there.");
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Alerts are blocked for this site. Allow notifications in your browser settings, then try again.");
  const reg = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  await navigator.serviceWorker.ready;
  const sub = (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }));
  const j = sub.toJSON() as { endpoint: string; keys: { p256dh: string; auth: string } };
  await api("/me/push", { method: "POST", body: { endpoint: j.endpoint, p256dh: j.keys.p256dh, auth: j.keys.auth } });
}

export async function turnOffPush(): Promise<void> {
  const sub = await currentSubscription();
  if (!sub) return;
  await api("/me/push/off", { method: "POST", body: { endpoint: sub.endpoint } });
  await sub.unsubscribe();
}
