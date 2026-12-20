"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Activity, ArrowRight, Bot, CalendarRange, CheckCircle2, CircleDashed, Link2, Send, ShieldHalf, Wallet } from "lucide-react";
import { money } from "@/lib/brokers";
import { api } from "@/lib/api";
import { CURRENT_PHASE } from "@/lib/nav";
import { useUser } from "@/lib/user";

type Dashboard = {
  operating_mode: { key: string; label: string; description: string };
  base_currency: string;
  timezone: string;
  accounts: { connected: number; total: number; equity: number | null; unrealised_pl: number | null; realised_pl: number | null;
    fees: number | null; real_money_equity: number; issues: string[] };
  positions: { open: number; orders: number; without_stop: number };
  risk: { risk_per_trade_pct: number; daily_loss_limit_pct: number; weekly_loss_limit_pct: number; max_positions: number; leverage_enabled: boolean };
  system: { database: string; ai_connected: boolean; ai_provider: string | null };
  conversations: number;
  weekly_recommendation: { available: boolean; generated_at?: string; top?: { name: string; symbol: string; bias: string; score: number }[]; no_opportunity_message?: string | null };
  recent_activity: { action: string; time: string }[];
};

const ACTIONS: Record<string, string> = {
  "user.registered": "Account created", "user.login": "Logged in", "user.logout": "Logged out", "user.login_failed": "Failed login attempt",
  "settings.updated": "Settings changed", "outlook.run": "Built the weekly outlook", "settings.updated_via_chat": "Settings changed by AI (on request)", "ai.chat": "Asked the AI analyst",
  "ai.tool_call": "AI used a tool", "ai.chat_failed": "AI request failed", "user.password_changed": "Password changed",
  "academy.add": "Added to the Academy", "academy.delete": "Removed from the Academy", "academy.retry": "Retried an Academy item",
  "academy.strategy_edit": "Edited a strategy form", "academy.transcript": "Added a video transcript",
  "lab.rules_confirm": "Confirmed strategy rules", "lab.rules_edit": "Edited strategy rules", "lab.run": "Started a strategy test",
  "lab.translate": "AI wrote strategy rules",
  "connection_created": "Added a connection", "connection_key_checked": "Checked an account key", "connection_paused": "Paused a connection",
  "connection_resumed": "Resumed a connection", "connection_removed": "Removed a connection", "connector_token_replaced": "New MT5 connector code",
  "mt5_connector_first_contact": "MT5 connector linked", "paper_account_reset": "Reset the paper account", "ai_sync_accounts": "AI refreshed your accounts",
  "trading.idea": "Made a trade idea", "trading.approved": "Approved a trade", "trading.rejected": "Rejected a trade idea",
  "trading.close": "Closed a trade", "trading.emergency_on": "Emergency stop ON", "trading.emergency_off": "Emergency stop off",
  "trading.account_on": "Switched trading on for an account", "trading.account_off": "Switched trading off for an account",
  "trading.live_unlocked": "Unlocked real-money trading", "trading.live_unlock_refused": "Real-money unlock refused",
  "trading.caps": "Changed real-money caps", "trading.strategy_on": "Switched a strategy on", "trading.strategy_off": "Switched a strategy off",
  "trading.protections": "Changed the extra safety limits", "mind.run": "Started a Market Mind study", "mind.on": "Switched Market Mind on",
  "mind.off": "Switched Market Mind off", "mind.library_add": "Added a strategy to Market Mind", "mind.library_remove": "Removed a strategy from Market Mind",
  "ai.trade_idea": "AI suggested a trade idea",
};

// Names not in the list above still read as words ("some_new.event" -> "Some new event").
function actionLabel(action: string): string {
  if (ACTIONS[action]) return ACTIONS[action];
  const words = action.replace(/[._]+/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : action;
}

const PHASES = ["Foundation", "Market research", "Weekly intelligence", "Academy", "Strategy lab", "Broker connections", "Trading + risk engine", "Optimisation"];

function Card({ title, icon: Icon, children, className = "" }: { title: string; icon: React.ElementType; children: React.ReactNode; className?: string }) {
  return (
    <section className={`rounded-2xl border border-line bg-panel p-5 ${className}`}>
      <div className="mb-4 flex items-center gap-2 text-sm text-muted"><Icon className="h-4 w-4 text-accent" />{title}</div>
      {children}
    </section>
  );
}

const pl = (v: number | null) => (v ?? 0) < 0 ? "text-down" : (v ?? 0) > 0 ? "text-up" : "";

function timeAgo(iso: string) {
  const s = Math.max(1, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

export default function Overview() {
  const { user } = useUser();
  const router = useRouter();
  const [d, setD] = useState<Dashboard | null>(null);
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");

  useEffect(() => { api<Dashboard>("/dashboard").then(setD).catch((e) => setErr(e.message)); }, []);

  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{greet}, {user.full_name.split(" ")[0]}</h1>
          <p className="mt-1 text-sm text-muted">Here is your MarketMind workspace.</p>
        </div>
        {d && (
          <div className="flex items-center gap-2 self-start rounded-xl border border-up/25 bg-up/5 px-3 py-2 text-sm">
            <span className="h-2 w-2 rounded-full bg-up" />
            <span className="font-medium">{d.operating_mode.label}</span>
            <span className="hidden text-muted sm:inline">· no orders can be placed</span>
          </div>
        )}
      </div>

      {err && <p className="mt-6 rounded-xl border border-down/30 bg-down/10 p-4 text-sm text-down">{err}</p>}

      {/* Quick ask */}
      <form onSubmit={(e) => { e.preventDefault(); if (q.trim()) router.push(`/app/analyst?q=${encodeURIComponent(q.trim())}`); }}
        className="mt-6 flex items-center gap-2 rounded-2xl border border-line bg-panel p-2 pl-4 focus-within:border-accent">
        <Bot className="h-5 w-5 shrink-0 text-accent" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask the AI analyst… e.g. How is gold doing this month?"
          className="min-w-0 flex-1 bg-transparent py-2 text-[15px] outline-none placeholder:text-faint" />
        <button aria-label="Ask" className="rounded-xl bg-accent p-2.5 text-white hover:bg-accent-strong"><Send className="h-4 w-4" /></button>
      </form>

      {d && (
        <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          <Card title="Account equity" icon={Wallet}>
            {d.accounts.connected === 0 ? (
              <>
                <p className="num text-3xl font-semibold text-faint">—</p>
                <p className="mt-3 text-sm text-muted">No account connected yet, so there are no balances to show.</p>
                <Link href="/app/connections" className="mt-2 inline-flex items-center gap-1 text-sm text-accent hover:underline">Connect an account <ArrowRight className="h-3.5 w-3.5" /></Link>
              </>
            ) : (
              <>
                <p className="num text-3xl font-semibold">{money(d.accounts.equity)}</p>
                <p className="mt-1 text-xs text-faint">{d.accounts.connected} account(s) · real money {money(d.accounts.real_money_equity)}</p>
                {d.accounts.issues[0] && <p className="mt-2 text-xs text-warn">{d.accounts.issues[0]}</p>}
              </>
            )}
            <div className="mt-4 grid grid-cols-3 gap-2 border-t border-line-soft pt-4 text-xs text-faint">
              <div><p>Realised (30d)</p><p className={`num mt-1 text-sm ${pl(d.accounts.realised_pl)}`}>{money(d.accounts.realised_pl)}</p></div>
              <div><p>Open P/L</p><p className={`num mt-1 text-sm ${pl(d.accounts.unrealised_pl)}`}>{money(d.accounts.unrealised_pl)}</p></div>
              <div><p>Fees (30d)</p><p className="num mt-1 text-sm">{money(d.accounts.fees)}</p></div>
            </div>
            {d.accounts.connected > 0 && <Link href="/app/portfolio" className="mt-4 inline-flex items-center gap-1 text-sm text-accent hover:underline">Open Portfolio <ArrowRight className="h-3.5 w-3.5" /></Link>}
          </Card>

          <Card title="This week's focus" icon={CalendarRange}>
            {!d.weekly_recommendation.available ? (
              <p className="text-sm text-muted">No weekly report yet. It is built every Sunday morning — or build one now on the Weekly Outlook page.</p>
            ) : d.weekly_recommendation.top && d.weekly_recommendation.top.length > 0 ? (
              <ul className="space-y-2">
                {d.weekly_recommendation.top.map((t) => (
                  <li key={t.symbol} className="flex items-center justify-between text-sm">
                    <span>{t.name} <span className={`text-xs ${t.bias === "long" ? "text-up" : "text-down"}`}>{t.bias}</span></span>
                    <span className="num text-accent">{t.score}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-warn">{d.weekly_recommendation.no_opportunity_message}</p>}
            <Link href="/app/outlook" className="mt-4 inline-flex items-center gap-1 text-sm text-accent hover:underline">Open the Weekly Outlook <ArrowRight className="h-3.5 w-3.5" /></Link>
          </Card>

          <Card title="Risk limits" icon={ShieldHalf}>
            <dl className="grid grid-cols-2 gap-3 text-sm">
              {[
                ["Risk per trade", `${d.risk.risk_per_trade_pct}%`], ["Daily loss limit", `${d.risk.daily_loss_limit_pct}%`],
                ["Weekly loss limit", `${d.risk.weekly_loss_limit_pct}%`], ["Max positions", d.risk.max_positions],
              ].map(([k, v]) => (
                <div key={String(k)} className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">{k}</dt><dd className="num mt-0.5">{v}</dd></div>
              ))}
            </dl>
            <p className="mt-3 text-xs text-faint">Leverage {d.risk.leverage_enabled ? "on" : "off"}. Checked by the risk engine before every trade.</p>
          </Card>

          <Card title="Positions & orders" icon={Link2}>
            <div className="flex gap-6">
              <div><p className="num text-2xl font-semibold">{d.positions.open}</p><p className="text-xs text-faint">Open positions</p></div>
              <div><p className="num text-2xl font-semibold">{d.positions.orders}</p><p className="text-xs text-faint">Open orders</p></div>
              <div><p className="num text-2xl font-semibold">{d.accounts.connected}</p><p className="text-xs text-faint">Accounts</p></div>
            </div>
            {d.positions.without_stop > 0
              ? <p className="mt-4 text-xs text-warn">{d.positions.without_stop} position(s) have no stop-loss at the broker.</p>
              : <p className="mt-4 text-xs text-faint">{d.accounts.connected ? "Straight from your brokers. MarketMind cannot trade yet." : "Real numbers from your broker appear once accounts are connected."}</p>}
          </Card>

          <Card title="System health" icon={Activity}>
            <ul className="space-y-2.5 text-sm">
              <li className="flex items-center justify-between"><span className="text-muted">Database</span><span className="flex items-center gap-1.5 text-up"><CheckCircle2 className="h-4 w-4" />Working</span></li>
              <li className="flex items-center justify-between">
                <span className="text-muted">AI analyst</span>
                {d.system.ai_connected
                  ? <span className="flex items-center gap-1.5 text-up"><CheckCircle2 className="h-4 w-4" />Connected</span>
                  : <span className="flex items-center gap-1.5 text-warn"><CircleDashed className="h-4 w-4" />Setup mode — needs AI key</span>}
              </li>
              <li className="flex items-center justify-between"><span className="text-muted">Live trading</span><span className="text-muted">Off</span></li>
            </ul>
          </Card>

          <Card title="Recent activity" icon={Activity}>
            {d.recent_activity.length === 0 ? <p className="text-sm text-muted">Nothing yet.</p> : (
              <ul className="space-y-2 text-sm">
                {d.recent_activity.slice(0, 5).map((a, i) => (
                  <li key={i} className="flex justify-between gap-3"><span className="truncate text-muted">{actionLabel(a.action)}</span><span className="shrink-0 text-xs text-faint">{timeAgo(a.time)}</span></li>
                ))}
              </ul>
            )}
          </Card>

          <Card title="Build progress" icon={CheckCircle2} className="md:col-span-2 xl:col-span-3">
            <ol className="grid gap-2 sm:grid-cols-4 lg:grid-cols-8">
              {PHASES.map((p, i) => {
                const n = i + 1, done = n <= CURRENT_PHASE;
                return (
                  <li key={p} className={`rounded-lg border px-3 py-2.5 ${done ? "border-up/30 bg-up/5" : n === CURRENT_PHASE + 1 ? "border-accent/40 bg-accent-soft" : "border-line-soft bg-panel-2"}`}>
                    <p className="num text-[11px] text-faint">Phase {n}{done ? " · done" : n === CURRENT_PHASE + 1 ? " · next" : ""}</p>
                    <p className="mt-0.5 text-xs">{p}</p>
                  </li>
                );
              })}
            </ol>
          </Card>
        </div>
      )}
    </div>
  );
}
