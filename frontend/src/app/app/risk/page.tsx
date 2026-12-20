"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, CircleAlert, Laptop, Loader2, ShieldCheck, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { ago, money } from "@/lib/brokers";
import { ACCESS_LABEL, type Check, MODE_LABEL } from "@/lib/trading";

type Status = {
  limits: { risk_per_trade_pct: number; daily_loss_limit_pct: number; weekly_loss_limit_pct: number; max_positions: number;
    leverage_enabled: boolean; live_max_risk_usd: number; live_daily_loss_usd: number };
  trading_equity_usd: number; losses: { today: number; week: number; live_today: number }; daily_cap_usd: number; weekly_cap_usd: number;
  mode: string; paused: boolean; paused_reason: string | null; paused_at: string | null; watchdog_seen_at: string | null; watchdog_ok: boolean;
  self_test: { case: string; passed: boolean }[]; self_test_ok: boolean; practice_trades: number; practice_needed: number;
  accounts: { id: string; label: string; provider: string; environment: "demo" | "live"; access_mode: string; status: string; key_can_trade: boolean;
    live_checklist?: { ready: boolean; items: Check[]; confirm_phrase: string } }[];
};
const btn = "inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs hover:border-accent disabled:opacity-50";
const field = "mt-1 w-full rounded-lg border border-line bg-panel-2 px-3 py-2 text-sm outline-none focus:border-accent";

function Bar({ used, cap, label }: { used: number; cap: number; label: string }) {
  const pct = cap > 0 ? Math.min(100, (used / cap) * 100) : 0;
  return (
    <div>
      <div className="flex justify-between text-sm"><span>{label}</span><span className="num text-muted">{money(used)} of {money(cap)}</span></div>
      <div className="mt-1.5 h-2 rounded-full bg-panel-2"><div className={`h-2 rounded-full ${pct >= 80 ? "bg-down" : pct >= 50 ? "bg-warn" : "bg-up"}`} style={{ width: `${Math.max(pct, 1)}%` }} /></div>
    </div>
  );
}

function LiveUnlock({ a, onDone }: { a: Status["accounts"][number]; onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [phrase, setPhrase] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const c = a.live_checklist!;
  async function go(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try { await api(`/risk/accounts/${a.id}/mode`, { method: "POST", body: { mode: "live_trading", password: pw, phrase } }); setPw(""); onDone(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="mt-3 border-t border-line pt-3">
      <p className="text-sm font-medium">Real-money checklist</p>
      <ul className="mt-2 space-y-1.5 text-sm">
        {c.items.map((i) => (
          <li key={i.key} className="flex gap-2">
            {i.passed ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-up" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-down" />}
            <span><span className={i.passed ? "" : "text-text"}>{i.label}</span> <span className="text-xs text-faint">— {i.detail}</span></span>
          </li>
        ))}
      </ul>
      {c.ready && (
        <form onSubmit={go} className="mt-3 rounded-xl border border-down/40 bg-down/5 p-3">
          <p className="text-sm font-medium text-down">Switch on REAL-MONEY trading for {a.label}</p>
          <p className="mt-1 text-xs text-muted">Every real-money trade will still wait for your Approve tap, with a stop-loss held at the broker.</p>
          <label className="mt-2 block text-xs">Type exactly: <b className="text-text">{c.confirm_phrase}</b>
            <input value={phrase} onChange={(e) => setPhrase(e.target.value)} className={field} autoComplete="off" /></label>
          <label className="mt-2 block text-xs">Your MarketMind password
            <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} className={field} autoComplete="current-password" /></label>
          {err && <p className="mt-2 text-sm text-down">{err}</p>}
          <button disabled={busy || phrase !== c.confirm_phrase || !pw} className="mt-3 rounded-lg bg-down px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
            {busy ? "Checking…" : "Switch on real money"}</button>
        </form>
      )}
    </div>
  );
}

export default function RiskPage() {
  const [s, setS] = useState<Status | null>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [caps, setCaps] = useState({ risk: "", day: "" });
  const load = useCallback(() => {
    api<Status>("/risk/status").then((r) => { setS(r); setCaps({ risk: String(r.limits.live_max_risk_usd), day: String(r.limits.live_daily_loss_usd) }); })
      .catch((e) => setErr(e.message));
  }, []);
  useEffect(load, [load]);
  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!s) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;

  async function mode(id: string, m: string) {
    setMsg("");
    try { await api(`/risk/accounts/${id}/mode`, { method: "POST", body: { mode: m } }); load(); } catch (e) { setMsg((e as Error).message); }
  }
  async function saveCaps(e: React.FormEvent) {
    e.preventDefault(); setMsg("");
    try { await api("/risk/caps", { method: "PATCH", body: { live_max_risk_usd: Number(caps.risk), live_daily_loss_usd: Number(caps.day) } }); setMsg("Saved."); load(); }
    catch (e) { setMsg((e as Error).message); }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6 lg:py-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Risk Centre</h1>
        <p className="mt-1 text-sm text-muted">Your limits, today&apos;s losses, the safety watcher and which accounts may trade. The risk engine is plain code — it keeps working if the AI is down.</p>
      </div>

      {s.paused && <p className="flex gap-2 rounded-xl border border-down/50 bg-down/10 p-3 text-sm"><XCircle className="mt-0.5 h-4 w-4 shrink-0 text-down" />
        <span><b className="text-down">Trading is stopped</b> <span className="text-muted">— {s.paused_reason} ({ago(s.paused_at)}). Switch it back on from the <Link href="/app/trading" className="underline">Trading</Link> page.</span></span></p>}

      <section className="grid gap-3 sm:grid-cols-3">
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="text-xs text-faint">Mode</p><p className="mt-1 font-medium">{MODE_LABEL[s.mode]}</p>
          <Link href="/app/settings" className="text-xs text-accent hover:underline">Change mode or limits</Link></div>
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="flex items-center gap-1.5 text-xs text-faint"><Laptop className="h-3.5 w-3.5" />PC safety watcher</p>
          <p className={`mt-1 font-medium ${s.watchdog_ok ? "text-up" : "text-warn"}`}>{s.watchdog_ok ? "Online" : "Offline"}</p>
          <p className="text-xs text-faint">{s.watchdog_seen_at ? `Last check-in ${ago(s.watchdog_seen_at)}` : "Start the MT5 connector on your PC"}</p></div>
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="flex items-center gap-1.5 text-xs text-faint"><ShieldCheck className="h-3.5 w-3.5" />Risk engine self-test</p>
          <p className={`mt-1 font-medium ${s.self_test_ok ? "text-up" : "text-down"}`}>{s.self_test.filter((t) => t.passed).length} / {s.self_test.length} passed</p>
          <p className="text-xs text-faint">Fixed safety scenarios, run every time this page opens</p></div>
      </section>

      <section className="space-y-4 rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Losses vs limits</h2>
        <Bar label={`Today (limit ${s.limits.daily_loss_limit_pct}%)`} used={s.losses.today} cap={s.daily_cap_usd} />
        <Bar label={`This week (limit ${s.limits.weekly_loss_limit_pct}%)`} used={s.losses.week} cap={s.weekly_cap_usd} />
        <Bar label="Real money today (cap)" used={s.losses.live_today} cap={s.limits.live_daily_loss_usd} />
        <p className="text-xs text-faint">Based on {money(s.trading_equity_usd)} in accounts with trading on. Reaching a limit stops trading automatically.
          Risk per trade {s.limits.risk_per_trade_pct}% · max {s.limits.max_positions} open positions · leverage {s.limits.leverage_enabled ? "on" : "off"}.</p>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Real-money caps</h2>
        <form onSubmit={saveCaps} className="mt-3 grid gap-3 sm:grid-cols-3">
          <label className="text-sm">Max money at risk per trade ($, up to 10)<input inputMode="decimal" value={caps.risk} onChange={(e) => setCaps({ ...caps, risk: e.target.value })} className={field} /></label>
          <label className="text-sm">Max real-money loss per day ($, up to 25)<input inputMode="decimal" value={caps.day} onChange={(e) => setCaps({ ...caps, day: e.target.value })} className={field} /></label>
          <div className="flex items-end"><button className="rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong">Save caps</button></div>
        </form>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Accounts</h2>
        <p className="mt-0.5 text-xs text-faint">Practice trades finished: {s.practice_trades} of {s.practice_needed} needed before real money or Fully Autonomous.</p>
        {msg && <p className="mt-2 text-sm text-muted">{msg}</p>}
        {s.accounts.length === 0 ? <p className="mt-3 text-sm text-muted">No accounts yet. Add one on the <Link href="/app/connections" className="text-accent hover:underline">Connections</Link> page.</p> : (
          <ul className="mt-3 space-y-3">
            {s.accounts.map((a) => (
              <li key={a.id} className="rounded-xl bg-panel-2 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div><p className="font-medium">{a.label} <span className="text-xs font-normal text-faint">{a.provider === "paper" ? "paper" : a.environment === "live" ? "real money" : "demo"}</span></p>
                    <p className={`text-xs ${a.access_mode === "live_trading" ? "text-down" : a.access_mode === "read_only" ? "text-faint" : "text-up"}`}>{ACCESS_LABEL[a.access_mode]}</p></div>
                  <div className="flex gap-2">
                    {a.provider !== "paper" && a.access_mode !== "read_only" && <button onClick={() => mode(a.id, "read_only")} className={btn}>Switch trading off</button>}
                    {a.provider !== "paper" && a.environment === "demo" && a.access_mode === "read_only" && <button onClick={() => mode(a.id, "demo_trading")} className={btn}>Switch on demo trading</button>}
                  </div>
                </div>
                {a.provider !== "paper" && !a.key_can_trade && <p className="mt-2 flex gap-1.5 text-xs text-warn"><CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  {a.provider === "mt5" ? "Algo trading is off in your MT5 terminal (or the connector hasn't reported yet)." : "This key is read-only. To trade, replace it with a key that can trade (never with withdrawals)."}</p>}
                {a.live_checklist && a.access_mode !== "live_trading" && <LiveUnlock a={a} onDone={load} />}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
