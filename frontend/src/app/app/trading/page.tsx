"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Bot, CheckCircle2, ChevronDown, CircleAlert, Loader2, OctagonX, Play, RefreshCw, ShieldCheck, Sparkles, User as UserIcon, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { ago, money, price } from "@/lib/brokers";
import { ACCESS_LABEL, MODE_LABEL, type Overview, type Position, type Proposal, SOURCE_TEXT, STATUS_TEXT } from "@/lib/trading";

const btn = "inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs hover:border-accent disabled:opacity-50";
const field = "mt-1.5 w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent";
const plTone = (v: number | null | undefined) => (v ?? 0) < 0 ? "text-down" : (v ?? 0) > 0 ? "text-up" : "";

function Checks({ p }: { p: Proposal }) {
  const [open, setOpen] = useState(p.status === "rejected");
  const checks = p.risk_check?.checks ?? [];
  const bad = checks.filter((c) => !c.passed);
  return (
    <div className="mt-2">
      <button onClick={() => setOpen(!open)} className="inline-flex items-center gap-1 text-xs text-muted hover:text-text">
        {bad.length ? <XCircle className="h-3.5 w-3.5 text-down" /> : <ShieldCheck className="h-3.5 w-3.5 text-up" />}
        Risk engine: {bad.length ? `${bad.length} check(s) failed` : `all ${checks.length} checks passed`}
        <ChevronDown className={`h-3.5 w-3.5 transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <ul className="mt-2 grid gap-1 text-xs sm:grid-cols-2">
          {checks.map((c) => (
            <li key={c.key} className="flex gap-1.5">
              {c.passed ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-up" /> : <XCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-down" />}
              <span className="text-muted"><b className="font-medium text-text">{c.label}.</b> {c.detail}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function IdeaCard({ p, accountEnv, onDone }: { p: Proposal; accountEnv?: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [confirm, setConfirm] = useState(false);
  const live = accountEnv === "live";
  const waiting = p.status === "awaiting_approval";
  const mins = Math.max(0, Math.round((new Date(p.expires_at).getTime() - Date.now()) / 60000));
  async function act(what: "approve" | "reject") {
    setBusy(true); setErr("");
    try { await api(`/trading/proposals/${p.id}/${what}`, { method: "POST" }); onDone(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); setConfirm(false); }
  }
  const Src = p.source === "ai" ? Bot : p.source === "strategy" ? Sparkles : UserIcon;
  return (
    <li className={`rounded-2xl border p-4 ${waiting ? (live ? "border-down/50 bg-down/5" : "border-accent/50 bg-panel") : "border-line bg-panel"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="font-medium">
            <span className={p.side === "buy" ? "text-up" : "text-down"}>{p.side === "buy" ? "Buy" : "Sell"}</span> {p.symbol}
            <span className="ml-2 text-xs font-normal text-faint">on {p.account}{live ? " · REAL MONEY" : ""}</span>
          </p>
          <p className="mt-0.5 flex items-center gap-1 text-xs text-faint"><Src className="h-3.5 w-3.5" />{SOURCE_TEXT[p.source]}{p.confidence != null ? ` · confidence ${p.confidence}%` : ""} · {ago(p.created_at)}</p>
        </div>
        <span className={`rounded-full border px-2 py-0.5 text-[11px] ${p.status === "filled" ? "border-up/30 text-up" : p.status === "rejected" || p.status === "failed" ? "border-down/30 text-down" : waiting ? "border-accent/40 text-accent" : "border-line text-faint"}`}>
          {STATUS_TEXT[p.status] ?? p.status}{waiting ? ` · ${mins} min left` : ""}</span>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        {[["Price now", price(p.entry_price)], ["Stop-loss", price(p.stop_loss)], ["Target", price(p.take_profit)],
          ["At risk", p.risk_amount != null ? `${money(p.risk_amount)} (${p.risk_pct}%)` : `${p.risk_pct}%`]].map(([k, v]) => (
          <div key={k} className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">{k}</dt><dd className="num mt-0.5">{v}</dd></div>
        ))}
      </dl>
      {p.reward_risk != null && <p className="mt-2 text-xs text-faint">Reward is {p.reward_risk}× the risk.{p.quantity ? ` Size ${price(p.quantity)} units.` : " Size is worked out on your PC from the money at risk."}</p>}
      {p.reason && <p className="mt-2 text-sm text-muted">{p.reason}</p>}
      {p.problem && <p className="mt-2 flex gap-1.5 text-sm text-down"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />{p.problem}</p>}
      <Checks p={p} />
      {waiting && (
        confirm ? (
          <div className="mt-3 rounded-xl border border-down/40 bg-down/10 p-3 text-sm">
            <p className="font-medium text-down">This uses REAL money. Approve?</p>
            <p className="mt-1 text-xs text-muted">The risk engine checks everything again with the latest price before sending. The stop-loss goes to the broker with the order.</p>
            <div className="mt-2 flex gap-2">
              <button disabled={busy} onClick={() => act("approve")} className="rounded-lg bg-down px-3 py-1.5 text-xs font-medium text-white">Yes, approve real-money trade</button>
              <button onClick={() => setConfirm(false)} className={btn}>Cancel</button>
            </div>
          </div>
        ) : (
          <div className="mt-3 flex gap-2">
            <button disabled={busy} onClick={() => (live ? setConfirm(true) : act("approve"))}
              className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}Approve</button>
            <button disabled={busy} onClick={() => act("reject")} className={btn}>Decline</button>
          </div>
        )
      )}
      {err && <p className="mt-2 text-sm text-down">{err}</p>}
    </li>
  );
}

function PositionCard({ p, onDone }: { p: Position; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const [err, setErr] = useState("");
  async function close() {
    setBusy(true); setErr("");
    try { await api(`/trading/positions/${p.id}/close`, { method: "POST" }); onDone(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); setSure(false); }
  }
  return (
    <li className="rounded-xl bg-panel-2 p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium"><span className={p.side === "buy" ? "text-up" : "text-down"}>{p.side}</span> {p.symbol}
          <span className="ml-1.5 text-xs font-normal text-faint">{p.account}{p.environment === "live" ? " · real" : ""}</span></span>
        <span className={`num ${plTone(p.open_pl)}`}>{money(p.open_pl, p.currency)}</span>
      </div>
      <p className="mt-1 text-xs text-faint">Size {price(p.quantity)} · entry {price(p.entry_price)} · stop {price(p.stop_loss)}
        {p.take_profit ? ` · target ${price(p.take_profit)}` : ""} · {p.stop_verified ? <span className="text-up">stop confirmed at broker</span> : <span className="text-warn">stop not confirmed</span>}</p>
      {p.status === "closing" ? <p className="mt-2 text-xs text-warn">Closing… (waiting for the broker or your PC)</p> : sure ? (
        <div className="mt-2 flex gap-2"><button disabled={busy} onClick={close} className="rounded-lg bg-down px-3 py-1.5 text-xs font-medium text-white">Yes, close now</button>
          <button onClick={() => setSure(false)} className={btn}>Keep</button></div>
      ) : <button onClick={() => setSure(true)} className={`${btn} mt-2`}>Close position</button>}
      {err && <p className="mt-1 text-xs text-down">{err}</p>}
    </li>
  );
}

function NewIdea({ ov, onDone }: { ov: Overview; onDone: () => void }) {
  const tradeable = ov.accounts.filter((a) => a.can_trade);
  const [acct, setAcct] = useState(tradeable[0]?.id ?? "");
  const [mk, setMk] = useState<{ symbol: string; name: string }[]>([]);
  const [symbol, setSymbol] = useState("");
  const [side, setSide] = useState<"buy" | "sell">("buy");
  const [now, setNow] = useState<number | null>(null);
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [risk, setRisk] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!acct) return;
    api<{ markets: { symbol: string; name: string }[] }>(`/trading/markets?account_id=${acct}`).then((r) => { setMk(r.markets); setSymbol(r.markets[0]?.symbol ?? ""); }).catch(() => setMk([]));
  }, [acct]);
  useEffect(() => {
    if (!symbol) return;
    setNow(null);
    api<{ price: number | null }>(`/trading/price?symbol=${encodeURIComponent(symbol)}`).then((r) => {
      setNow(r.price);
      if (r.price) { // starting point: 1% stop, 2× target — change them to your plan
        const d = r.price * 0.01, s = side === "buy" ? 1 : -1, dp = r.price < 10 ? 5 : 2;
        setStop((r.price - s * d).toFixed(dp)); setTarget((r.price + s * 2 * d).toFixed(dp));
      }
    }).catch(() => setNow(null));
  }, [symbol, side]);

  if (!tradeable.length) {
    return <p className="text-sm text-muted">No account has trading switched on. Add a <Link href="/app/connections" className="text-accent hover:underline">paper account</Link>, or switch on demo trading in the <Link href="/app/risk" className="text-accent hover:underline">Risk Centre</Link>.</p>;
  }
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      await api("/trading/proposals", { method: "POST", body: { account_id: acct, symbol, side, stop_loss: Number(stop), take_profit: Number(target),
        risk_pct: risk ? Number(risk) : undefined, reason } });
      setReason(""); onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
      <label className="text-sm font-medium">Account<select value={acct} onChange={(e) => setAcct(e.target.value)} className={field}>
        {tradeable.map((a) => <option key={a.id} value={a.id}>{a.label} ({ACCESS_LABEL[a.access_mode]})</option>)}</select></label>
      <label className="text-sm font-medium">Market<select value={symbol} onChange={(e) => setSymbol(e.target.value)} className={field}>
        {mk.map((m) => <option key={m.symbol} value={m.symbol}>{m.name}</option>)}</select></label>
      <div className="text-sm font-medium">Direction
        <div className="mt-1.5 grid grid-cols-2 gap-2">
          {(["buy", "sell"] as const).map((s) => <button key={s} type="button" onClick={() => setSide(s)}
            className={`rounded-xl border py-2.5 text-sm ${side === s ? (s === "buy" ? "border-up bg-up/10 text-up" : "border-down bg-down/10 text-down") : "border-line bg-panel-2"}`}>{s === "buy" ? "Buy (price goes up)" : "Sell (price goes down)"}</button>)}
        </div>
      </div>
      <div className="text-sm"><span className="font-medium">Price now</span><p className="num mt-1.5 rounded-xl bg-panel-2 px-3 py-2.5">{now ? price(now) : "—"}</p></div>
      <label className="text-sm font-medium">Stop-loss<input inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)} className={field} required /></label>
      <label className="text-sm font-medium">Target<input inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} className={field} required /></label>
      <label className="text-sm font-medium">Risk % (blank = your setting)<input inputMode="decimal" value={risk} onChange={(e) => setRisk(e.target.value)} className={field} placeholder="e.g. 0.25" /></label>
      <label className="text-sm font-medium">Why? (optional)<input value={reason} onChange={(e) => setReason(e.target.value)} className={field} maxLength={1000} /></label>
      {err && <p className="text-sm text-down sm:col-span-2">{err}</p>}
      <div className="sm:col-span-2">
        <button disabled={busy || !symbol || !now} className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
          {busy && <Loader2 className="h-4 w-4 animate-spin" />}Check with the risk engine</button>
        <p className="mt-1.5 text-xs text-faint">Nothing is sent yet: the idea is checked, then waits for your Approve (or, in Fully Autonomous on paper/demo, strategy ideas go straight through).</p>
      </div>
    </form>
  );
}

function StopPanel({ ov, onDone }: { ov: Overview; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  async function go(path: string, body?: object) {
    setBusy(true);
    try { await api(path, { method: "POST", body }); onDone(); } finally { setBusy(false); setOpen(false); }
  }
  if (ov.paused) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-down/50 bg-down/10 p-4">
        <p className="flex items-start gap-2 text-sm"><OctagonX className="mt-0.5 h-5 w-5 shrink-0 text-down" /><span><b className="text-down">Trading is stopped.</b> <span className="text-muted">{ov.paused_reason}</span></span></p>
        {open ? <div className="flex gap-2"><button disabled={busy} onClick={() => go("/trading/resume")} className="rounded-lg bg-up px-3 py-1.5 text-xs font-medium text-white">Yes, switch trading back on</button>
          <button onClick={() => setOpen(false)} className={btn}>Not yet</button></div>
          : <button onClick={() => setOpen(true)} className={btn}><Play className="h-3.5 w-3.5" />Switch trading back on</button>}
      </div>
    );
  }
  return open ? (
    <div className="rounded-2xl border border-down/50 bg-down/10 p-4 text-sm">
      <p className="font-medium text-down">Emergency stop</p>
      <p className="mt-1 text-muted">Blocks all new trades and cancels every idea or order still waiting. Your broker-side stop-losses stay in place.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button disabled={busy} onClick={() => go("/trading/emergency-stop", { reason: "Emergency stop pressed" })} className="rounded-lg bg-down px-3 py-2 text-xs font-medium text-white">Stop new trades</button>
        <button disabled={busy} onClick={() => go("/trading/emergency-stop", { reason: "Emergency stop pressed (close all)", close_all: true })} className="rounded-lg border border-down px-3 py-2 text-xs font-medium text-down">Stop AND close MarketMind&apos;s positions</button>
        <button onClick={() => setOpen(false)} className={btn}>Cancel</button>
      </div>
    </div>
  ) : (
    <button onClick={() => setOpen(true)} className="inline-flex items-center gap-2 rounded-xl border border-down/60 px-4 py-2.5 text-sm font-medium text-down hover:bg-down/10">
      <OctagonX className="h-4 w-4" />Emergency stop</button>
  );
}

type Strat = { active: { id: string; strategy: string; account: string; symbol: string; timeframe: string; risk_pct: number; enabled: boolean; last_checked_at: string | null; last_signal_time: string | null }[];
  tested: { id: string; name: string; verdict: string; stale: boolean; market: string; timeframe: string }[] };

function Strategies({ ov }: { ov: Overview }) {
  const [s, setS] = useState<Strat | null>(null);
  const [spec, setSpec] = useState("");
  const [acct, setAcct] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { api<Strat>("/trading/strategies").then(setS).catch(() => {}); }, []);
  useEffect(load, [load]);
  const tradeable = ov.accounts.filter((a) => a.can_trade);
  async function on(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg("");
    try { await api("/trading/strategies", { method: "POST", body: { spec_id: spec, account_id: acct || tradeable[0]?.id } }); setMsg("Switched on."); load(); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  async function scan() {
    setBusy(true); setMsg("");
    try { const r = await api<{ results: { strategy: string; result: string; note?: string }[] }>("/trading/strategies/scan", { method: "POST" });
      setMsg(r.results.length ? r.results.map((x) => `${x.strategy}: ${x.result}${x.note ? ` (${x.note})` : ""}`).join(" · ") : "No strategy is switched on."); load(); }
    catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  if (!s) return null;
  const usable = s.tested.filter((t) => !t.stale && (t.verdict === "passed" || t.verdict === "mixed"));
  return (
    <div>
      {s.active.length > 0 && (
        <ul className="space-y-2">
          {s.active.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-panel-2 px-3 py-2.5 text-sm">
              <div><p className="font-medium">{a.strategy} <span className="text-xs font-normal text-faint">{a.symbol} · {a.timeframe} · {a.account} · risk {a.risk_pct}%</span></p>
                <p className="text-xs text-faint">Last checked {ago(a.last_checked_at)}{a.last_signal_time ? ` · last signal ${new Date(a.last_signal_time).toLocaleString()}` : ""}</p></div>
              <button onClick={async () => { await api(`/trading/strategies/${a.id}`, { method: "PATCH", body: { enabled: !a.enabled } }); load(); }}
                className={btn}>{a.enabled ? "Switch off" : "Switch on"}</button>
            </li>
          ))}
        </ul>
      )}
      {usable.length > 0 && tradeable.length > 0 ? (
        <form onSubmit={on} className="mt-3 flex flex-col gap-2 sm:flex-row">
          <select value={spec} onChange={(e) => setSpec(e.target.value)} className={`${field} mt-0`} required>
            <option value="">Pick a tested strategy…</option>
            {usable.map((t) => <option key={t.id} value={t.id}>{t.name} ({t.verdict}, {t.market} {t.timeframe})</option>)}
          </select>
          <select value={acct} onChange={(e) => setAcct(e.target.value)} className={`${field} mt-0`}>
            {tradeable.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
          <button disabled={busy || !spec} className="shrink-0 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white disabled:opacity-50">Switch on</button>
        </form>
      ) : <p className="mt-2 text-sm text-muted">Strategies that pass the <Link href="/app/strategy" className="text-accent hover:underline">Strategy Lab</Link> can be switched on here (Mixed results: paper only).</p>}
      <div className="mt-3 flex items-center gap-3">
        {s.active.length > 0 && <button disabled={busy} onClick={scan} className={btn}><RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />Check for signals now</button>}
        <p className="text-xs text-faint">Checked automatically while the PC connector runs (and once a day).</p>
      </div>
      {msg && <p className="mt-2 text-xs text-muted">{msg}</p>}
    </div>
  );
}

export default function TradingPage() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<Overview>("/trading/overview").then(setOv).catch((e) => setErr(e.message)); }, []);
  useEffect(() => { load(); const t = setInterval(load, 20000); return () => clearInterval(t); }, [load]);
  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!ov) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;
  const env = Object.fromEntries(ov.accounts.map((a) => [a.id, a.environment]));
  const waiting = ov.proposals.filter((p) => p.status === "awaiting_approval");
  const recent = ov.proposals.filter((p) => p.status !== "awaiting_approval").slice(0, 12);
  return (
    <div className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Trading</h1>
          <p className="mt-1 text-sm text-muted">Trade ideas, your approvals and open positions. Every idea passes the risk engine first.</p>
        </div>
        {!ov.paused && <StopPanel ov={ov} onDone={load} />}
      </div>
      {ov.paused && <StopPanel ov={ov} onDone={load} />}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="text-xs text-faint">Mode</p><p className="mt-1 font-medium">{MODE_LABEL[ov.mode]}</p>
          <Link href="/app/settings" className="text-xs text-accent hover:underline">Change</Link></div>
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="text-xs text-faint">PC safety watcher</p>
          <p className={`mt-1 font-medium ${ov.watchdog_ok ? "text-up" : "text-warn"}`}>{ov.watchdog_ok ? "Online" : "Offline"}</p>
          <p className="text-xs text-faint">{ov.watchdog_age_s == null ? "Never checked in" : `Checked in ${Math.round(ov.watchdog_age_s / 60)} min ago`}</p></div>
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="text-xs text-faint">Lost today</p><p className="num mt-1 font-medium">{money(ov.losses.today)}</p>
          <Link href="/app/risk" className="text-xs text-accent hover:underline">Limits</Link></div>
        <div className="rounded-2xl border border-line bg-panel p-4"><p className="text-xs text-faint">Open positions</p><p className="num mt-1 font-medium">{ov.open_positions.length}</p></div>
      </div>
      {ov.mode === "research" && (
        <p className="flex gap-2 rounded-xl border border-warn/30 bg-warn/10 p-3 text-sm text-warn"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <span>You&apos;re in Research Only mode, so every idea is blocked. Pick Paper Trading or Approval-Based in <Link href="/app/settings" className="underline">Settings</Link>.</span></p>
      )}

      {waiting.length > 0 && (
        <section aria-label="Waiting for you">
          <h2 className="mb-2 font-semibold">Waiting for you <span className="text-sm font-normal text-faint">({waiting.length})</span></h2>
          <ul className="space-y-3">{waiting.map((p) => <IdeaCard key={p.id} p={p} accountEnv={env[p.account_id]} onDone={load} />)}</ul>
        </section>
      )}

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Open positions</h2>
        {ov.open_positions.length === 0 ? <p className="mt-2 text-sm text-muted">None. (Positions you opened yourself at the broker show on the Portfolio page.)</p>
          : <ul className="mt-3 space-y-2">{ov.open_positions.map((p) => <PositionCard key={p.id} p={p} onDone={load} />)}</ul>}
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">New trade idea</h2>
        <div className="mt-3"><NewIdea ov={ov} onDone={load} /></div>
      </section>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Strategies switched on</h2>
        <div className="mt-3"><Strategies ov={ov} /></div>
      </section>

      {recent.length > 0 && (
        <section>
          <h2 className="mb-2 font-semibold">Recent ideas</h2>
          <ul className="space-y-3">{recent.map((p) => <IdeaCard key={p.id} p={p} accountEnv={env[p.account_id]} onDone={load} />)}</ul>
        </section>
      )}

      {ov.closed_positions.length > 0 && (
        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="font-semibold">Closed trades</h2>
          <ul className="mt-2 divide-y divide-line-soft text-sm">
            {ov.closed_positions.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-3 py-2">
                <div className="min-w-0"><p className="truncate">{p.side} {p.symbol} <span className="text-xs text-faint">{p.account}</span></p>
                  <p className="text-xs text-faint">{price(p.entry_price)} → {price(p.exit_price)} · {p.close_reason} · {ago(p.closed_at)}</p></div>
                <span className={`num shrink-0 ${plTone(p.pnl)}`}>{money(p.pnl, p.currency)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="text-center text-xs text-faint">Every step is saved in the <Link href="/app/journal" className="text-accent hover:underline">Journal</Link>, which can&apos;t be edited.</p>
    </div>
  );
}
