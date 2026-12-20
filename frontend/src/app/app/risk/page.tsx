"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Laptop, Loader2, Lock, OctagonX, ShieldCheck, Timer, Unlock, X, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { ago, money } from "@/lib/brokers";
import { MODE_LABEL, type Overview, type TradingAccount } from "@/lib/trading";
import { Confirm, MoneyBadge, inputCls } from "@/components/trading/parts";

const TICK_URL = "https://marketmind-api-woad.vercel.app/api/cron/trading-tick";

type Checklist = { items: { key: string; label: string; ok: boolean }[]; ready: boolean; confirm_text: string; unlocked: boolean };

function Box({ title, icon: Icon, children }: { title: string; icon: React.ElementType; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <h2 className="mb-3 flex items-center gap-2 font-medium"><Icon className="h-4 w-4 text-accent" />{title}</h2>
      {children}
    </section>
  );
}

function Unlocker({ a, confirmText, onDone }: { a: TradingAccount; confirmText: string; onDone: (m: string, ok: boolean) => void }) {
  const [c, setC] = useState<Checklist | null>(null);
  const [pw, setPw] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { api<Checklist>(`/trading/accounts/${a.id}/live-checklist`).then(setC).catch((e) => setErr(e.message)); }, [a.id]);
  async function unlock(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      await api(`/trading/accounts/${a.id}/unlock`, { method: "POST", body: { password: pw, confirm_text: typed } });
      setPw(""); onDone(`Real-money trading unlocked for ${a.label}. Every real trade still needs your tap.`, true);
    } catch (e2) { setErr((e2 as Error).message); }
    setBusy(false);
  }
  if (!c) return <p className="mt-2 text-xs text-faint">{err || "Loading the checklist…"}</p>;
  return (
    <div className="mt-3 rounded-xl border border-line bg-panel-2/50 p-3">
      <p className="text-sm font-medium">Real-money checklist</p>
      <ul className="mt-2 space-y-1 text-sm">
        {c.items.map((i) => (
          <li key={i.key} className="flex gap-2">{i.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-up" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-down" />}
            <span className={i.ok ? "" : "text-muted"}>{i.label}</span></li>
        ))}
      </ul>
      {c.ready ? (
        <form onSubmit={unlock} className="mt-3 space-y-2">
          <label className="block"><span className="mb-1 block text-sm">Your MarketMind password</span>
            <input type="password" required autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} className={inputCls} /></label>
          <label className="block"><span className="mb-1 block text-sm">Type: <b className="text-text">{confirmText}</b></span>
            <input required value={typed} onChange={(e) => setTyped(e.target.value)} className={inputCls} autoComplete="off" /></label>
          <button disabled={busy} className="rounded-xl bg-down px-4 py-2.5 text-sm font-semibold text-white hover:bg-down/90 disabled:opacity-50">{busy ? "Checking…" : "Unlock real money"}</button>
        </form>
      ) : <p className="mt-2 text-xs text-muted">Every line must be ticked before real money can be unlocked.</p>}
      {err && <p role="alert" className="mt-2 text-sm text-down">{err}</p>}
    </div>
  );
}

function AccountRow({ a, ov, onDone }: { a: TradingAccount; ov: Overview; onDone: (m: string, ok: boolean) => void }) {
  const [showUnlock, setShowUnlock] = useState(false);
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  async function setTrading(on: boolean) {
    setBusy(true);
    try {
      await api(`/trading/accounts/${a.id}/trading`, { method: "POST", body: { on } });
      onDone(on ? `Demo trading switched on for ${a.label}.` : `Trading switched off for ${a.label}. Open trades keep their stop-losses.`, true);
    } catch (e) { onDone((e as Error).message, false); }
    setBusy(false); setAsk(false);
  }
  const state = a.money === "paper" ? "Paper trades allowed" : a.access_mode === "live_trading" ? "Real-money trading UNLOCKED"
    : a.access_mode === "demo_trading" ? "Demo trading on" : "Read-only";
  return (
    <li className="rounded-xl border border-line p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{a.label}</span><MoneyBadge m={a.money} />
        <span className="text-xs text-faint">{a.provider_name}</span>
        <span className={`ml-auto text-xs ${a.access_mode === "live_trading" ? "text-down" : a.access_mode === "read_only" ? "text-faint" : "text-up"}`}>{state}</span>
      </div>
      <p className="num mt-1 text-sm text-muted">{a.equity === null ? "No balance yet" : money(a.equity, a.currency)}{!a.fresh && a.money !== "paper" ? " · balance is old" : ""}</p>
      {a.money === "demo" && (
        a.access_mode === "demo_trading"
          ? <button onClick={() => setTrading(false)} disabled={busy} className="mt-2 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint">Switch trading off</button>
          : <div className="mt-2">
              <button onClick={() => setTrading(true)} disabled={busy || !a.key_allows_trading} className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-40">Switch demo trading on</button>
              {!a.key_allows_trading && <p className="mt-1 text-xs text-warn">{a.provider === "mt5" ? "Allow trading in the MT5 connector (version 2) and switch on Algo Trading in MT5 first." : "This key can't trade. Make a new demo key with spot trading on (never withdrawals) on the Connections page."}</p>}
            </div>
      )}
      {a.money === "real" && (
        a.access_mode === "live_trading"
          ? <button onClick={() => setAsk(true)} className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint"><Lock className="h-3.5 w-3.5" />Lock real money again</button>
          : <>
              <button onClick={() => setShowUnlock(!showUnlock)} className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-down/40 px-3 py-1.5 text-sm text-down hover:bg-down/10"><Unlock className="h-3.5 w-3.5" />{showUnlock ? "Hide checklist" : "Unlock real money…"}</button>
              {showUnlock && <Unlocker a={a} confirmText={ov.live_confirm_text} onDone={onDone} />}
            </>
      )}
      {ask && (
        <Confirm title="Lock real money?" confirmLabel="Lock it" busy={busy} onCancel={() => setAsk(false)} onConfirm={() => setTrading(false)}>
          <p>{a.label} goes back to read-only. Open trades keep their stop-losses at the broker. To trade real money again you go through the checklist.</p>
        </Confirm>
      )}
    </li>
  );
}

export default function RiskPage() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState<{ text: string; ok: boolean } | null>(null);
  const [caps, setCaps] = useState({ risk: "", day: "", pw: "" });
  const [capBusy, setCapBusy] = useState(false);
  const [prot, setProt] = useState({ dd: "", streak: "", pause: "", open: "", pw: "" });
  const [protBusy, setProtBusy] = useState(false);
  const load = useCallback(() => api<Overview>("/trading/overview").then((o) => {
    setOv(o); setCaps((c) => ({ ...c, risk: String(o.limits.live_max_risk_usd), day: String(o.limits.live_daily_loss_usd) }));
    setProt((p) => ({ ...p, dd: String(o.limits.max_drawdown_pct), streak: String(o.limits.max_losing_streak),
      pause: String(o.limits.losing_streak_pause_hours), open: String(o.limits.max_open_risk_pct) }));
  }).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  const done = useCallback((text: string, ok: boolean) => { setToast({ text, ok }); load(); }, [load]);

  async function saveCaps(e: React.FormEvent) {
    e.preventDefault(); setCapBusy(true);
    try {
      await api("/trading/caps", { method: "PATCH", body: { live_max_risk_usd: Number(caps.risk), live_daily_loss_usd: Number(caps.day), password: caps.pw || null } });
      setCaps((c) => ({ ...c, pw: "" })); done("Real-money caps saved.", true);
    } catch (e2) { setToast({ text: (e2 as Error).message, ok: false }); }
    setCapBusy(false);
  }

  async function saveProt(e: React.FormEvent) {
    e.preventDefault(); setProtBusy(true);
    try {
      await api("/trading/protections", { method: "PATCH", body: { max_drawdown_pct: Number(prot.dd), max_losing_streak: Number(prot.streak),
        losing_streak_pause_hours: Number(prot.pause), max_open_risk_pct: Number(prot.open), password: prot.pw || null } });
      setProt((p) => ({ ...p, pw: "" })); done("Safety limits saved.", true);
    } catch (e2) { setToast({ text: (e2 as Error).message, ok: false }); }
    setProtBusy(false);
  }

  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!ov) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;
  const l = ov.limits;
  const raising = Number(caps.risk) > l.live_max_risk_usd || Number(caps.day) > l.live_daily_loss_usd;
  const loosening = Number(prot.dd) > l.max_drawdown_pct || Number(prot.streak) > l.max_losing_streak
    || Number(prot.pause) < l.losing_streak_pause_hours || Number(prot.open) > l.max_open_risk_pct;

  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-6 sm:px-6 lg:py-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Risk Centre</h1>
        <p className="mt-1 text-sm text-muted">The safety checks are plain code with no AI, so they keep working if the AI is down. Mode: <Link href="/app/settings" className="text-text hover:text-accent">{MODE_LABEL[ov.mode]}</Link>.</p>
      </div>
      {toast && (
        <div role="status" className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${toast.ok ? "border-up/30 bg-up/5 text-up" : "border-down/30 bg-down/5 text-down"}`}>
          <span className="flex-1">{toast.text}</span><button onClick={() => setToast(null)} aria-label="Dismiss"><X className="h-4 w-4" /></button>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <Box title="Emergency stop" icon={OctagonX}>
          {ov.emergency_stop
            ? <p className="text-sm"><b className="text-down">ON</b> <span className="text-muted">since {ago(ov.emergency_at)}. No new trades can start.</span></p>
            : <p className="text-sm text-muted"><b className="text-up">Off.</b> Trades can start after the safety checks.</p>}
          <Link href="/app/trading" className="mt-3 inline-block text-sm text-accent hover:underline">{ov.emergency_stop ? "Switch it off on the Trading page →" : "The big red button is on the Trading page →"}</Link>
        </Box>
        <Box title="Safety watcher (MT5 connector on your PC)" icon={Laptop}>
          {ov.watcher.has_connector
            ? <p className="text-sm">{ov.watcher.online ? <b className="text-up">Online</b> : <b className="text-down">Offline</b>} <span className="text-muted">· last check-in {ago(ov.watcher.last_seen)}</span></p>
            : <p className="text-sm text-muted">Not set up yet. Add an MT5 connection on the <Link href="/app/connections" className="text-accent hover:underline">Connections</Link> page and run the connector.</p>}
          <p className="mt-2 text-xs text-faint">It must be online for real-money trading and for automatic demo trading. If it stops for over 3 minutes, those pause on their own.</p>
        </Box>
      </div>

      <Box title="Your limits (checked before every trade)" icon={ShieldCheck}>
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {[["Risk per trade", `${l.risk_per_trade_pct}%`], ["Daily loss limit", `${l.daily_loss_limit_pct}%`], ["Weekly loss limit", `${l.weekly_loss_limit_pct}%`],
            ["Max open trades", String(l.max_positions)], ["Leverage", l.leverage ? "On" : "Off"], ["Finished trades", `${ov.finished_trades.paper} paper · ${ov.finished_trades.demo} demo · ${ov.finished_trades.real} real`]].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-panel-2 px-3 py-2.5"><dt className="text-xs text-faint">{k}</dt><dd className="num mt-0.5 text-sm">{v}</dd></div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-faint">Also checked every time: a stop-loss on the right side, a target at least 1.5× the risk after costs, a fresh price, an open market, no big news in the next hour, one trade per market, no repeats.</p>
      </Box>

      <Box title="Extra safety limits" icon={ShieldCheck}>
        <form onSubmit={saveProt} className="grid gap-3 sm:grid-cols-2">
          <label><span className="mb-1 block text-sm">Stop new trades when the account is this far below its peak (%)</span>
            <input inputMode="decimal" value={prot.dd} onChange={(e) => setProt({ ...prot, dd: e.target.value })} className={`num ${inputCls}`} /></label>
          <label><span className="mb-1 block text-sm">All open trades together may risk at most (% of the account)</span>
            <input inputMode="decimal" value={prot.open} onChange={(e) => setProt({ ...prot, open: e.target.value })} className={`num ${inputCls}`} /></label>
          <label><span className="mb-1 block text-sm">Pause after this many losses in a row</span>
            <input inputMode="numeric" value={prot.streak} onChange={(e) => setProt({ ...prot, streak: e.target.value })} className={`num ${inputCls}`} /></label>
          <label><span className="mb-1 block text-sm">Pause for (hours)</span>
            <input inputMode="numeric" value={prot.pause} onChange={(e) => setProt({ ...prot, pause: e.target.value })} className={`num ${inputCls}`} /></label>
          {loosening && <label className="sm:col-span-2"><span className="mb-1 block text-sm">Password (to loosen a limit)</span><input type="password" value={prot.pw} onChange={(e) => setProt({ ...prot, pw: e.target.value })} className={inputCls} /></label>}
          <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
            <button disabled={protBusy} className="rounded-xl border border-line bg-panel-2 px-4 py-2.5 text-sm hover:border-accent disabled:opacity-50">Save limits</button>
            <p className="text-xs text-faint">Checked per account before every trade, for every idea (yours, the AI&apos;s, a strategy&apos;s or Market Mind&apos;s). The peak is the highest balance in the last 90 days. Making a limit stricter needs no password.</p>
          </div>
        </form>
      </Box>

      <Box title="Real-money caps (in US dollars)" icon={Lock}>
        <form onSubmit={saveCaps} className="grid gap-3 sm:grid-cols-3">
          <label><span className="mb-1 block text-sm">Most risk per trade ($)</span><input inputMode="decimal" value={caps.risk} onChange={(e) => setCaps({ ...caps, risk: e.target.value })} className={`num ${inputCls}`} /></label>
          <label><span className="mb-1 block text-sm">Most loss per day ($)</span><input inputMode="decimal" value={caps.day} onChange={(e) => setCaps({ ...caps, day: e.target.value })} className={`num ${inputCls}`} /></label>
          {raising && <label><span className="mb-1 block text-sm">Password (to raise a cap)</span><input type="password" value={caps.pw} onChange={(e) => setCaps({ ...caps, pw: e.target.value })} className={inputCls} /></label>}
          <div className="sm:col-span-3 flex flex-wrap items-center gap-3">
            <button disabled={capBusy} className="rounded-xl border border-line bg-panel-2 px-4 py-2.5 text-sm hover:border-accent disabled:opacity-50">Save caps</button>
            <p className="text-xs text-faint">Today&apos;s real-money result: <span className="num">{money(l.real_today_usd)}</span>. Highest allowed: $10 a trade, $25 a day.</p>
          </div>
        </form>
      </Box>

      <Box title="Accounts" icon={Unlock}>
        {ov.accounts.length === 0 ? <p className="text-sm text-muted">No accounts yet. <Link href="/app/connections" className="text-accent hover:underline">Add one</Link>.</p>
          : <ul className="space-y-3">{ov.accounts.map((a) => <AccountRow key={a.id} a={a} ov={ov} onDone={done} />)}</ul>}
      </Box>

      <Box title="Keep trades checked when the app is closed (free)" icon={Timer}>
        <p className="text-sm text-muted">Paper trades and exchange targets are checked whenever the Trading page is open or your MT5 connector checks in. To check them every 5 minutes even when both are off, add a free job at cron-job.org:</p>
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm text-muted">
          <li>Sign in at cron-job.org and press <b className="text-text">Create cronjob</b>.</li>
          <li>Title: MarketMind checker. URL: <code className="num break-all rounded bg-panel-2 px-1.5 py-0.5 text-xs text-text">{TICK_URL}</code></li>
          <li>Schedule: every 5 minutes. Save.</li>
        </ol>
        <p className="mt-2 text-xs text-faint">This address needs no password: it can only run the checks MarketMind would run anyway, at most once a minute. Stop-losses for exchange and MT5 trades sit at the broker either way.</p>
      </Box>
    </div>
  );
}
