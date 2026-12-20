"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  CircleAlert, FlaskConical, Hand, Loader2, OctagonX, Plus, Power, RefreshCw, ShieldAlert, ShieldCheck, X,
} from "lucide-react";
import { api } from "@/lib/api";
import { ago, money, price } from "@/lib/brokers";
import { type CheckResult, type Idea, MODE_LABEL, type Overview, SOURCE_LABEL, type Trade } from "@/lib/trading";
import { Checks, Confirm, MoneyBadge, inputCls, plTone } from "@/components/trading/parts";

type Strategies = {
  passed_tests: { id: string; strategy: string; symbol: string; market: string; timeframe: string; can_switch_on: boolean; why_not: string }[];
  switched_on: { id: string; strategy: string; market: string; timeframe: string; account: string | null; active: boolean;
    last_scan_at: string | null; last_note: string | null }[];
};

function Section({ title, sub, right, children }: { title: string; sub?: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div><h2 className="font-medium">{title}</h2>{sub && <p className="mt-0.5 text-sm text-muted">{sub}</p>}</div>
        {right}
      </div>
      {children}
    </section>
  );
}

function Levels({ entry, stop, target, label = "Price" }: { entry: number | null; stop: number; target: number; label?: string }) {
  return (
    <dl className="num grid grid-cols-3 gap-2 text-sm">
      <div className="rounded-lg bg-panel-2 px-2.5 py-1.5"><dt className="text-[11px] text-faint">{label}</dt><dd>{price(entry)}</dd></div>
      <div className="rounded-lg bg-panel-2 px-2.5 py-1.5"><dt className="text-[11px] text-faint">Stop-loss</dt><dd className="text-down">{price(stop)}</dd></div>
      <div className="rounded-lg bg-panel-2 px-2.5 py-1.5"><dt className="text-[11px] text-faint">Target</dt><dd className="text-up">{price(target)}</dd></div>
    </dl>
  );
}

function SideTag({ side }: { side: "buy" | "sell" }) {
  return <span className={`rounded-md px-1.5 py-0.5 text-xs font-semibold ${side === "buy" ? "bg-up/15 text-up" : "bg-down/15 text-down"}`}>{side === "buy" ? "BUY" : "SELL"}</span>;
}

function IdeaCard({ i, onDone }: { i: Idea; onDone: (msg: string, ok: boolean) => void }) {
  const [busy, setBusy] = useState<"" | "approve" | "reject">("");
  const [ask, setAsk] = useState(false);
  async function act(what: "approve" | "reject") {
    setBusy(what);
    try {
      await api(`/trading/proposals/${i.id}/${what}`, { method: "POST" });
      onDone(what === "approve" ? "Approved. The trade is being placed." : "Rejected.", true);
    } catch (e) { onDone((e as Error).message, false); }
    setBusy(""); setAsk(false);
  }
  const mins = Math.max(0, Math.round((new Date(i.expires_at).getTime() - Date.now()) / 60000));
  return (
    <li className="rounded-xl border border-line bg-panel-2/40 p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <SideTag side={i.side} /><span className="font-medium">{i.market}</span><MoneyBadge m={i.money} />
        <span className="text-xs text-faint">on {i.account} · from {SOURCE_LABEL[i.source]} · {mins} min left</span>
      </div>
      {i.reason && <p className="mt-2 text-sm text-muted">{i.reason}</p>}
      <div className="mt-3"><Levels entry={i.entry_price} stop={i.stop_loss} target={i.take_profit} label="Price when checked" /></div>
      <p className="mt-2 text-sm">Risks <b className="num">{money(i.risk_amount, i.currency)}</b>{i.reward_risk ? <> · target is <b className="num">{i.reward_risk}×</b> the risk after costs</> : null}</p>
      <div className="mt-2"><Checks checks={i.checks} /></div>
      <div className="mt-3 flex gap-2">
        <button onClick={() => (i.money === "real" ? setAsk(true) : act("approve"))} disabled={!!busy}
          className="flex-1 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50 sm:flex-none">
          {busy === "approve" ? "Placing…" : "Approve"}
        </button>
        <button onClick={() => act("reject")} disabled={!!busy} className="flex-1 rounded-xl border border-line px-4 py-2.5 text-sm hover:border-faint disabled:opacity-50 sm:flex-none">
          {busy === "reject" ? "…" : "Reject"}
        </button>
      </div>
      {ask && (
        <Confirm title="Approve a real-money trade?" confirmLabel="Yes, use real money" danger busy={busy === "approve"}
          onCancel={() => setAsk(false)} onConfirm={() => act("approve")}>
          <p>{i.side === "buy" ? "Buy" : "Sell"} {i.market} on <b className="text-text">{i.account}</b>, risking up to <b className="text-text">{money(i.risk_amount, i.currency)}</b> of real money.</p>
          <p>MarketMind checks everything again with a fresh price before sending it.</p>
        </Confirm>
      )}
    </li>
  );
}

function TradeRow({ t, onDone }: { t: Trade; onDone: (msg: string, ok: boolean) => void }) {
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const live = t.status === "open" || t.status === "closing" || t.status === "opening";
  async function close() {
    setBusy(true);
    try {
      await api(`/trading/positions/${t.id}/close`, { method: "POST" });
      onDone(t.provider === "mt5" ? "Close sent to your PC connector." : "Trade closed.", true);
    } catch (e) { onDone((e as Error).message, false); }
    setBusy(false); setAsk(false);
  }
  const result = live ? t.open_pl : t.pnl;
  return (
    <li className="rounded-xl border border-line bg-panel-2/40 p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <SideTag side={t.side} /><span className="font-medium">{t.market}</span><MoneyBadge m={t.money} />
        <span className="text-xs text-faint">{t.account}{t.broker_symbol && t.broker_symbol !== t.symbol ? ` · ${t.broker_symbol}` : ""}</span>
        <span className={`num ml-auto text-sm font-semibold ${plTone(result)}`}>{result === null || result === undefined ? "—" : money(result, t.currency)}</span>
      </div>
      <div className="mt-2"><Levels entry={t.entry_price} stop={t.stop_loss} target={t.take_profit} label={live ? "Entry" : "Entry"} /></div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
        {t.status === "opening" && <span className="flex items-center gap-1 text-warn"><Loader2 className="h-3 w-3 animate-spin" />Waiting for {t.provider === "mt5" ? "your PC connector" : "the broker"}</span>}
        {t.status === "closing" && <span className="flex items-center gap-1 text-warn"><Loader2 className="h-3 w-3 animate-spin" />Closing</span>}
        {live && t.status !== "opening" && (t.stop_confirmed
          ? <span className="flex items-center gap-1 text-up"><ShieldCheck className="h-3.5 w-3.5" />{t.money === "paper" ? "Stop-loss watched by MarketMind" : "Stop-loss confirmed at the broker"}</span>
          : <span className="flex items-center gap-1 text-down"><ShieldAlert className="h-3.5 w-3.5" />Stop-loss NOT confirmed</span>)}
        {t.quantity !== null && <span className="num">{t.lots ? `${t.lots} lot` : `${Number(t.quantity.toPrecision(6))} units`}</span>}
        {live && t.last_price !== null && <span className="num">Now {price(t.last_price)} ({ago(t.last_checked_at)})</span>}
        {!live && t.close_reason_text && <span>{t.status === "failed" ? "Not placed" : `Closed: ${t.close_reason_text}`} · {ago(t.closed_at)}</span>}
        {!live && t.status === "failed" && !t.close_reason_text && <span className="text-down">Not placed (see the journal)</span>}
      </div>
      {t.status === "open" && (
        <button onClick={() => setAsk(true)} className="mt-3 rounded-xl border border-line px-4 py-2 text-sm hover:border-down hover:text-down">Close trade</button>
      )}
      {ask && (
        <Confirm title="Close this trade now?" confirmLabel="Close it" danger={t.money === "real"} busy={busy} onCancel={() => setAsk(false)} onConfirm={close}>
          <p>{t.market} on {t.account} will be closed at the current price{t.money === "paper" ? " (pretend money)" : ""}.</p>
        </Confirm>
      )}
    </li>
  );
}

function NewTrade({ ov, onDone }: { ov: Overview; onDone: (msg: string, ok: boolean) => void }) {
  const tradable = ov.accounts.filter((a) => a.can_trade_now);
  const [f, setF] = useState({ account_id: tradable[0]?.id ?? "", symbol: "EURUSD", side: "buy" as "buy" | "sell", stop_loss: "", take_profit: "", reason: "" });
  const [res, setRes] = useState<CheckResult | null>(null);
  const [busy, setBusy] = useState<"" | "check" | "place">("");
  const [err, setErr] = useState("");
  const [ask, setAsk] = useState(false);
  const acct = ov.accounts.find((a) => a.id === f.account_id);
  const body = { ...f, stop_loss: Number(f.stop_loss), take_profit: Number(f.take_profit) };
  const set = (k: keyof typeof f, v: string) => { setF({ ...f, [k]: v }); setRes(null); setErr(""); };

  async function check() {
    setBusy("check"); setErr("");
    try { setRes(await api<CheckResult>("/trading/check", { method: "POST", body })); } catch (e) { setErr((e as Error).message); }
    setBusy("");
  }
  async function place() {
    setBusy("place"); setErr("");
    try {
      const r = await api<{ proposal: Idea; position: Trade | null; message?: string }>("/trading/proposals", { method: "POST", body: { ...body, place: true } });
      if (r.position) { onDone(r.position.provider === "mt5" ? "Sent to your PC connector. It's placed within about a minute." : "Trade placed.", true); setRes(null); }
      else setErr(r.message ?? "The safety checks blocked it: " + r.proposal.failed.join(", "));
    } catch (e) { setErr((e as Error).message); }
    setBusy(""); setAsk(false);
  }

  if (tradable.length === 0) {
    return (
      <p className="text-sm text-muted">No account can trade yet. Add a <Link href="/app/connections" className="text-accent hover:underline">paper account</Link>, or switch trading on for a demo account in the <Link href="/app/risk" className="text-accent hover:underline">Risk Centre</Link>.</p>
    );
  }
  const ready = f.stop_loss && f.take_profit && Number(f.stop_loss) > 0 && Number(f.take_profit) > 0;
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <label><span className="mb-1 block text-sm">Account</span>
          <select value={f.account_id} onChange={(e) => set("account_id", e.target.value)} className={inputCls}>
            {tradable.map((a) => <option key={a.id} value={a.id}>{a.label} ({a.money === "real" ? "real money" : a.money})</option>)}
          </select>
        </label>
        <label><span className="mb-1 block text-sm">Market</span>
          <select value={f.symbol} onChange={(e) => set("symbol", e.target.value)} className={inputCls}>
            {ov.markets.map((m) => <option key={m.symbol} value={m.symbol}>{m.name}</option>)}
          </select>
        </label>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {(["buy", "sell"] as const).map((s) => (
          <button key={s} type="button" onClick={() => set("side", s)}
            className={`rounded-xl border py-2.5 text-sm font-medium ${f.side === s ? (s === "buy" ? "border-up bg-up/10 text-up" : "border-down bg-down/10 text-down") : "border-line bg-panel-2 text-muted"}`}>
            {s === "buy" ? "Buy (expect a rise)" : "Sell (expect a fall)"}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <label><span className="mb-1 block text-sm">Stop-loss price</span><input inputMode="decimal" value={f.stop_loss} onChange={(e) => set("stop_loss", e.target.value)} className={`num ${inputCls}`} placeholder={f.side === "buy" ? "below the price" : "above the price"} /></label>
        <label><span className="mb-1 block text-sm">Target price</span><input inputMode="decimal" value={f.take_profit} onChange={(e) => set("take_profit", e.target.value)} className={`num ${inputCls}`} placeholder={f.side === "buy" ? "above the price" : "below the price"} /></label>
      </div>
      <label className="block"><span className="mb-1 block text-sm">Why? <span className="text-faint">(optional, saved in the journal)</span></span>
        <input value={f.reason} maxLength={1000} onChange={(e) => set("reason", e.target.value)} className={inputCls} /></label>
      <p className="text-xs text-faint">You don&apos;t pick the size: MarketMind works it out from your risk limit ({ov.limits.risk_per_trade_pct}% of the account) and the stop-loss distance.</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={check} disabled={!ready || !!busy} className="rounded-xl border border-line px-4 py-2.5 text-sm hover:border-accent disabled:opacity-50">
          {busy === "check" ? "Checking…" : "Run the safety checks"}
        </button>
        <button type="button" onClick={() => (acct?.money === "real" ? setAsk(true) : place())} disabled={!res?.passed || !!busy}
          className="rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-40">
          {busy === "place" ? "Placing…" : `Place ${acct?.money === "real" ? "real-money" : acct?.money ?? ""} trade`}
        </button>
      </div>
      {err && <p role="alert" className="text-sm text-down">{err}</p>}
      {res && (
        <div className={`rounded-xl border p-3 ${res.passed ? "border-up/30 bg-up/5" : "border-down/30 bg-down/5"}`}>
          <p className="text-sm">
            Price now <b className="num">{price(res.price.price)}</b>
            {res.passed && <> · risks <b className="num">{money(res.size.risk_amount, res.size.currency)}</b>
              {res.size.units ? <> · size <span className="num">{Number(res.size.units.toPrecision(6))}</span> units</> : <> · lots worked out on your PC</>}</>}
          </p>
          {res.notes.length > 0 && <ul className="mt-1 text-xs text-warn">{res.notes.map((n) => <li key={n}>• {n}</li>)}</ul>}
          <div className="mt-2"><Checks checks={res.checks} open={!res.passed} /></div>
        </div>
      )}
      {ask && res && (
        <Confirm title="Place a real-money trade?" confirmLabel="Yes, use real money" danger busy={busy === "place"} onCancel={() => setAsk(false)} onConfirm={place}>
          <p>{f.side === "buy" ? "Buy" : "Sell"} on <b className="text-text">{acct?.label}</b>, risking up to <b className="text-text">{money(res.size.risk_amount, res.size.currency)}</b> of real money, with the stop-loss at {f.stop_loss}.</p>
        </Confirm>
      )}
    </div>
  );
}

function StrategiesPanel({ ov, onDone }: { ov: Overview; onDone: (msg: string, ok: boolean) => void }) {
  const [s, setS] = useState<Strategies | null>(null);
  const [pick, setPick] = useState<Record<string, string>>({});
  const load = useCallback(() => { api<Strategies>("/trading/strategies").then(setS).catch(() => setS({ passed_tests: [], switched_on: [] })); }, []);
  useEffect(load, [load]);
  const tradable = ov.accounts.filter((a) => a.can_trade_now);
  async function on(runId: string) {
    try {
      await api("/trading/strategies", { method: "POST", body: { run_id: runId, account_id: pick[runId] ?? tradable[0]?.id } });
      onDone("Strategy switched on. It suggests a trade when its rules match after a candle closes.", true); load();
    } catch (e) { onDone((e as Error).message, false); }
  }
  async function off(id: string) {
    try { await api(`/trading/strategies/${id}`, { method: "DELETE" }); onDone("Strategy switched off.", true); load(); } catch (e) { onDone((e as Error).message, false); }
  }
  if (!s) return <p className="text-sm text-faint">Loading…</p>;
  const active = s.switched_on.filter((a) => a.active);
  return (
    <div className="space-y-3">
      {active.length > 0 && (
        <ul className="space-y-2">
          {active.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-panel-2/40 p-3 text-sm">
              <Power className="h-4 w-4 text-up" /><span className="font-medium">{a.strategy}</span>
              <span className="text-muted">{a.market} · {a.timeframe} · {a.account}</span>
              <button onClick={() => off(a.id)} className="ml-auto rounded-lg border border-line px-3 py-1.5 text-xs hover:border-down">Switch off</button>
              <p className="w-full text-xs text-faint">{a.last_note ?? "Waiting for the next candle to close."}{a.last_scan_at ? ` · checked ${ago(a.last_scan_at)}` : ""}</p>
            </li>
          ))}
        </ul>
      )}
      {s.passed_tests.length === 0 ? (
        <p className="text-sm text-muted">No strategy has passed the <Link href="/app/strategy" className="text-accent hover:underline">Strategy Lab</Link> yet. Only a test with the verdict <b>Passed</b> can suggest trades.</p>
      ) : (
        <ul className="space-y-2">
          {s.passed_tests.map((t) => (
            <li key={t.id} className="rounded-xl border border-line p-3 text-sm">
              <p className="font-medium">{t.strategy}</p>
              <p className="text-xs text-muted">{t.market} · {t.timeframe} · passed the Lab</p>
              {t.can_switch_on && tradable.length > 0 ? (
                <div className="mt-2 flex flex-wrap gap-2">
                  <select value={pick[t.id] ?? tradable[0]?.id} onChange={(e) => setPick({ ...pick, [t.id]: e.target.value })} className={`${inputCls} sm:w-auto`}>
                    {tradable.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </select>
                  <button onClick={() => on(t.id)} className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong">Switch on</button>
                </div>
              ) : <p className="mt-1 text-xs text-warn">{t.why_not || "Add an account that can trade first."}</p>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function TradingPage() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [err, setErr] = useState("");
  const [toast, setToast] = useState<{ text: string; ok: boolean } | null>(null);
  const [adding, setAdding] = useState(false);
  const [stopAsk, setStopAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(() => api<Overview>("/trading/overview").then(setOv).catch((e) => setErr(e.message)), []);
  const refresh = useCallback(async () => {
    setRefreshing(true);
    try { await api("/trading/refresh", { method: "POST" }); } catch { /* the overview still loads */ }
    await load(); setRefreshing(false);
  }, [load]);
  useEffect(() => { refresh(); const t = setInterval(refresh, 60_000); return () => clearInterval(t); }, [refresh]);

  const done = useCallback((text: string, ok: boolean) => { setToast({ text, ok }); load(); }, [load]);
  const hasLive = useMemo(() => ov?.accounts.some((a) => a.access_mode === "live_trading") ?? false, [ov]);

  async function emergency(on: boolean, closeAll = false) {
    setBusy(true);
    try {
      const r = await api<{ closing: number; problems: string[] }>("/trading/emergency", { method: "POST", body: { on, close_all: closeAll } });
      setToast({ text: on ? `Emergency stop is ON.${closeAll ? ` Closing ${r.closing} trade(s).` : ""}${r.problems.length ? " Problems: " + r.problems.join("; ") : ""}` : "Emergency stop is off.", ok: true });
    } catch (e) { setToast({ text: (e as Error).message, ok: false }); }
    setBusy(false); setStopAsk(false); load();
    window.dispatchEvent(new Event("mm:mode-changed"));
  }

  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!ov) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;

  return (
    <div className="mx-auto max-w-5xl space-y-4 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Trading</h1>
          <p className="mt-1 text-sm text-muted">Mode: <Link href="/app/settings" className="font-medium text-text hover:text-accent">{MODE_LABEL[ov.mode]}</Link>. Every trade passes the safety checks and has a stop-loss.</p>
        </div>
        <div className="flex gap-2">
          <button onClick={refresh} disabled={refreshing} aria-label="Refresh" className="rounded-xl border border-line p-2.5 hover:border-accent disabled:opacity-50"><RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} /></button>
          {ov.emergency_stop
            ? <button onClick={() => emergency(false)} disabled={busy} className="inline-flex items-center gap-2 rounded-xl border border-up/40 px-4 py-2.5 text-sm text-up hover:bg-up/10">Switch emergency stop off</button>
            : <button onClick={() => setStopAsk(true)} className="inline-flex items-center gap-2 rounded-xl bg-down px-4 py-2.5 text-sm font-semibold text-white hover:bg-down/90"><OctagonX className="h-4 w-4" />Emergency stop</button>}
        </div>
      </div>

      {toast && (
        <div role="status" className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${toast.ok ? "border-up/30 bg-up/5 text-up" : "border-down/30 bg-down/5 text-down"}`}>
          <span className="flex-1">{toast.text}</span><button onClick={() => setToast(null)} aria-label="Dismiss"><X className="h-4 w-4" /></button>
        </div>
      )}
      {ov.emergency_stop && (
        <div className="flex gap-3 rounded-xl border border-down/40 bg-down/10 p-4 text-sm"><OctagonX className="h-5 w-5 shrink-0 text-down" />
          <p><b className="text-down">Emergency stop is on.</b> <span className="text-muted">No new trades can start. Open trades keep their stop-losses. {ov.emergency_reason}</span></p></div>
      )}
      {ov.mode === "research" && (
        <div className="flex gap-3 rounded-xl border border-warn/30 bg-warn/10 p-4 text-sm"><CircleAlert className="h-5 w-5 shrink-0 text-warn" />
          <p className="text-muted"><b className="text-text">Trading is off.</b> Your mode is Research Only. Choose Paper Trading or Approval-Based in <Link href="/app/settings" className="text-accent hover:underline">Settings</Link> to start.</p></div>
      )}
      {hasLive && !ov.watcher.online && (
        <div className="flex gap-3 rounded-xl border border-down/30 bg-down/5 p-4 text-sm"><ShieldAlert className="h-5 w-5 shrink-0 text-down" />
          <p className="text-muted"><b className="text-text">Safety watcher offline.</b> The MT5 connector on your PC last checked in {ov.watcher.last_seen ? ago(ov.watcher.last_seen) : "never"}, so real-money trading is paused.</p></div>
      )}

      <Section title={`Waiting for your approval (${ov.waiting.length})`} sub="Ideas from the AI or your strategies. Nothing happens until you approve.">
        {ov.waiting.length === 0 ? <p className="flex items-center gap-2 text-sm text-faint"><Hand className="h-4 w-4" />Nothing waiting.</p>
          : <ul className="space-y-3">{ov.waiting.map((i) => <IdeaCard key={i.id} i={i} onDone={done} />)}</ul>}
      </Section>

      <Section title={`Open trades (${ov.open.length})`} sub={ov.open.length ? "Paper trades are checked every 5 minutes (crypto) or 15 minutes (others) while MarketMind is running its checks." : undefined}>
        {ov.open.length === 0 ? <p className="text-sm text-faint">No open trades.</p> : <ul className="space-y-3">{ov.open.map((t) => <TradeRow key={t.id} t={t} onDone={done} />)}</ul>}
      </Section>

      <Section title="New trade" right={!adding && <button onClick={() => setAdding(true)} className="inline-flex items-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm hover:border-accent"><Plus className="h-4 w-4" />New trade</button>}>
        {adding ? <NewTrade ov={ov} onDone={(m, ok) => { done(m, ok); if (ok) setAdding(false); }} />
          : <p className="text-sm text-muted">Set your own trade with a stop-loss and target. The safety checks run before anything is placed.</p>}
      </Section>

      <Section title="Strategies" sub="Strategies that passed the Strategy Lab can suggest trades after each candle closes." right={<FlaskConical className="h-4 w-4 text-accent" />}>
        <StrategiesPanel ov={ov} onDone={done} />
      </Section>

      <Section title="Recent trades" right={<Link href="/app/journal" className="text-sm text-accent hover:underline">Full journal →</Link>}>
        {ov.closed.length === 0 ? <p className="text-sm text-faint">No finished trades yet.</p> : <ul className="space-y-3">{ov.closed.map((t) => <TradeRow key={t.id} t={t} onDone={done} />)}</ul>}
      </Section>

      {stopAsk && (
        <Confirm title="Emergency stop" confirmLabel="Stop new trades" danger busy={busy} onCancel={() => setStopAsk(false)} onConfirm={() => emergency(true, false)}>
          <p>No new trades can start, and ideas waiting for approval are cancelled. Open trades keep their stop-losses.</p>
          <button type="button" disabled={busy} onClick={() => emergency(true, true)}
            className="mt-1 w-full rounded-xl border border-down/50 px-4 py-2.5 text-sm font-medium text-down hover:bg-down/10 disabled:opacity-50">
            Stop AND close all MarketMind trades now
          </button>
        </Confirm>
      )}
    </div>
  );
}
