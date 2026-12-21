"use client";
import { useCallback, useEffect, useState } from "react";
import { BellRing, CheckCircle2, ChevronDown, Info, RefreshCw, Radio, TriangleAlert, XCircle } from "lucide-react";
import { inputCls } from "@/components/trading/parts";
import { api } from "@/lib/api";
import {
  TF, currentSubscription, price, pushSupported, timeLeft, turnOffPush, turnOnPush, type PushStatus, type Record_, type SignalItem,
  type SignalsPage,
} from "@/lib/signals";

const btn = "inline-flex items-center justify-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm hover:border-faint disabled:opacity-50";
const btnMain = "inline-flex items-center justify-center gap-1.5 rounded-xl bg-accent px-3.5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50";

function r(v: number | null | undefined): string {
  return v === null || v === undefined ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(2)}R`;
}

function RecordBox({ title, rec, note }: { title: string; rec: Record_; note: string }) {
  return (
    <div className="rounded-2xl border border-line bg-panel p-4">
      <p className="text-sm font-semibold">{title}</p>
      <p className="mt-0.5 text-xs text-faint">{note}</p>
      {rec.finished === 0 ? (
        <p className="mt-3 text-sm text-muted">{rec.signals === 0 ? "No signals yet." : `${rec.open} open, none finished yet.`}</p>
      ) : (
        <div className="mt-3 grid grid-cols-3 gap-2 text-center">
          <div><p className="num text-lg font-semibold">{rec.wins}/{rec.finished}</p><p className="text-[11px] text-faint">hit target</p></div>
          <div><p className={`num text-lg font-semibold ${rec.total_r < 0 ? "text-down" : rec.total_r > 0 ? "text-up" : ""}`}>{r(rec.total_r)}</p><p className="text-[11px] text-faint">total</p></div>
          <div><p className="num text-lg font-semibold">{r(rec.avg_r)}</p><p className="text-[11px] text-faint">average</p></div>
        </div>
      )}
    </div>
  );
}

function Row({ k, v, tone }: { k: string; v: React.ReactNode; tone?: string }) {
  return <div className="flex items-baseline justify-between gap-3 py-1.5"><span className="text-sm text-muted">{k}</span><span className={`num text-right text-sm ${tone ?? ""}`}>{v}</span></div>;
}

function SignalCard({ s, onAnswer, busy }: { s: SignalItem; onAnswer?: (id: string, a: "took" | "skipped") => void; busy?: boolean }) {
  const buy = s.side === "buy";
  const live = s.can_take;
  const p = s.proof?.this_type ?? {};
  return (
    <article className={`rounded-2xl border p-4 sm:p-5 ${live ? "border-accent/40 bg-panel" : "border-line bg-panel/60"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-lg font-semibold">
            <span className={buy ? "text-up" : "text-down"}>{buy ? "BUY" : "SELL"}</span> {s.market}
          </p>
          <p className="text-xs text-faint">{TF[s.timeframe] ?? s.timeframe} chart · {new Date(s.created_at).toLocaleString()}</p>
        </div>
        {live ? (
          <span className="rounded-full border border-accent/40 bg-accent-soft px-2.5 py-1 text-xs text-accent">{timeLeft(s.take_by)}</span>
        ) : (
          <span className={`rounded-full border px-2.5 py-1 text-xs ${s.status === "target" ? "border-up/30 bg-up/10 text-up" : s.status === "stop" ? "border-down/30 bg-down/10 text-down" : "border-line bg-panel-2 text-muted"}`}>
            {s.status === "open" ? "Too late to enter" : s.status_text}{s.result_r !== null && s.status !== "open" ? ` · ${r(s.result_r)}` : ""}
          </span>
        )}
      </div>

      <div className="mt-3 divide-y divide-line-soft rounded-xl border border-line-soft bg-panel-2/50 px-3">
        <Row k="Entry (about)" v={price(s.entry)} />
        <Row k="Stop-loss" v={price(s.stop_loss)} tone="text-down" />
        <Row k="Take-profit" v={price(s.take_profit)} tone="text-up" />
        <Row k="Reward vs risk" v={s.reward_risk ? `${s.reward_risk}x` : "—"} />
        {live && <Row k={buy ? "Don't buy above" : "Don't sell below"} v={price(s.dont_enter_past)} />}
      </div>

      <div className={`mt-3 rounded-xl border p-3 text-sm ${s.my_size.ready ? "border-line bg-panel-2" : "border-warn/30 bg-warn/5"}`}>
        <p className="text-xs text-faint">Your size{s.half_size ? " (half size: the market type is only fairly sure)" : ""}</p>
        <p className="mt-0.5">{s.my_size.text}</p>
        {s.my_size.trade_value_usd ? <p className="mt-1 text-xs text-faint">Trade value about ${s.my_size.trade_value_usd.toLocaleString()}. Forex and gold trades use your broker&apos;s margin.</p> : null}
      </div>

      <p className="mt-3 text-sm leading-relaxed text-muted">{s.reason}</p>
      {s.max_bars ? <p className="mt-1 text-xs text-faint">If neither level is hit after {s.max_bars} candles, close it. You&apos;ll get an alert if the strategy says to close early.</p> : null}

      <details className="mt-3 text-sm">
        <summary className="flex cursor-pointer items-center gap-1 text-xs text-accent"><ChevronDown className="h-3.5 w-3.5" />The proof</summary>
        <p className="mt-2 text-muted">
          On past prices it had never seen, {s.strategy || "this strategy"} made {p.trades ?? "—"} trades in this market type: wins {p.win_rate_pct ?? "—"}%,
          average {r(p.mean_r ?? null)} a trade after costs{p.profit_factor ? `, wins ${p.profit_factor}x the losses` : ""}.
          Past results don&apos;t promise future ones.
        </p>
      </details>

      {onAnswer && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {s.my_answer && <span className="mr-1 inline-flex items-center gap-1 text-xs text-muted">{s.my_answer === "took" ? <CheckCircle2 className="h-4 w-4 text-up" /> : <XCircle className="h-4 w-4 text-faint" />}
            You {s.my_answer === "took" ? "took it" : "skipped it"}.</span>}
          {(live || s.my_answer !== "took") && s.status === "open" && (
            <>
              {live && <button disabled={busy || s.my_answer === "took"} onClick={() => onAnswer(s.id, "took")} className={btnMain}>I took it</button>}
              <button disabled={busy || s.my_answer === "skipped"} onClick={() => onAnswer(s.id, "skipped")} className={btn}>Skipped</button>
            </>
          )}
        </div>
      )}
    </article>
  );
}

function Alerts() {
  const [st, setSt] = useState<PushStatus | null>(null);
  const [on, setOn] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setSt(await api<PushStatus>("/me/push"));
    setOn(!!(await currentSubscription().catch(() => null)));
  }, []);
  useEffect(() => { load().catch(() => setSt(null)); }, [load]);
  if (!st) return null;
  if (!st.ready) return <p className="text-xs text-faint">Phone alerts aren&apos;t set up on the server yet. You still get alerts in the bell.</p>;
  async function toggle() {
    setBusy(true); setMsg("");
    try {
      if (on) { await turnOffPush(); setMsg("Alerts are off on this device."); }
      else { await turnOnPush(st!.public_key!); setMsg("Alerts are on for this device."); }
      await load();
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <button onClick={toggle} disabled={busy} className={on ? btn : btnMain}><BellRing className="h-4 w-4" />{on ? "Turn off alerts on this device" : "Turn on alerts on this device"}</button>
        {on && <button disabled={busy} onClick={() => api<{ sent: number }>("/me/push/test", { method: "POST" }).then((x) => setMsg(x.sent ? "Test alert sent." : "The test alert didn't arrive. Try turning alerts off and on."))} className={btn}>Send a test</button>}
      </div>
      {!pushSupported() && <p className="text-xs text-faint">On iPhone: open MarketMind in Safari, tap Share → Add to Home Screen, then open it from the Home Screen to turn alerts on.</p>}
      {msg && <p className="text-xs text-muted">{msg}</p>}
    </div>
  );
}

export default function SignalsPage() {
  const [d, setD] = useState<SignalsPage | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [bal, setBal] = useState("");
  const [saveMsg, setSaveMsg] = useState("");

  const load = useCallback(() => api<SignalsPage>("/signals").then((x) => { setD(x); setBal(x.balance ? String(x.balance) : ""); }).catch((e) => setErr(e.message)), []);
  useEffect(() => {
    load().then(() => api<{ ran: boolean; new?: number; closed?: number }>("/signals/refresh", { method: "POST" })
      .then((x) => { if (x.ran && ((x.new ?? 0) > 0 || (x.closed ?? 0) > 0)) load(); }).catch(() => undefined));
    const t = setInterval(load, 60_000);
    return () => clearInterval(t);
  }, [load]);

  async function answer(id: string, action: "took" | "skipped") {
    setBusy(true);
    try { await api(`/signals/${id}/answer`, { method: "POST", body: { action } }); await load(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  async function saveSettings(alerts: boolean) {
    setSaveMsg("");
    const n = bal.trim() === "" ? null : Number(bal.replace(/[, $]/g, ""));
    if (n !== null && (!isFinite(n) || n < 0)) { setSaveMsg("Type your balance as a number, like 300."); return; }
    await api("/signals/settings", { method: "PATCH", body: { balance: n, alerts } });
    setSaveMsg("Saved.");
    await load();
  }

  if (err && !d) return <div className="mx-auto max-w-4xl px-4 py-10 text-sm text-down">{err}</div>;
  if (!d) return <div className="mx-auto max-w-4xl px-4 py-10 text-sm text-muted">Loading…</div>;
  const proven = d.markets.filter((m) => m.proven).length;

  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><Radio className="h-5 w-5 text-accent" /></div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Signals</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted">Trades you can place by hand at your own broker. A signal only comes when a strategy has proven itself for the market type right now, so they are rare. No proof means no signal.</p>
        </div>
      </div>

      {err && <p className="mt-4 rounded-xl border border-down/30 bg-down/10 p-3 text-sm text-down">{err}</p>}
      {!d.signals_on && <p className="mt-4 rounded-xl border border-warn/30 bg-warn/10 p-3 text-sm text-warn">Signals are paused by the owner right now.</p>}

      <div className="mt-6 grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          <h2 className="text-base font-semibold">Open now</h2>
          {d.current.length === 0 ? (
            <div className="rounded-2xl border border-line bg-panel p-5 text-sm text-muted">
              <p className="font-medium text-text">No signal right now.</p>
              <p className="mt-1">{proven === 0
                ? "No strategy has passed its proof yet, so Market Mind says NO TRADE everywhere. That protects your money; signals start once a study proves an edge."
                : "The proven strategies are waiting for their next set-up. You'll get an alert when one comes."}</p>
            </div>
          ) : d.current.map((s) => <SignalCard key={s.id} s={s} onAnswer={answer} busy={busy} />)}

          <h2 className="pt-2 text-base font-semibold">Earlier signals</h2>
          {d.recent.length === 0 ? <p className="text-sm text-muted">None yet.</p> : d.recent.map((s) => <SignalCard key={s.id} s={s} onAnswer={answer} busy={busy} />)}
        </div>

        <aside className="space-y-4">
          <div className="rounded-2xl border border-line bg-panel p-4">
            <p className="text-sm font-semibold">Your balance for sizes</p>
            <p className="mt-0.5 text-xs text-faint">The money in the broker account you place signals with, in US dollars. Each signal risks {d.risk_pct}% of it (your limit in Risk Centre).</p>
            <div className="mt-3 flex gap-2">
              <input inputMode="decimal" value={bal} onChange={(e) => setBal(e.target.value)} placeholder="e.g. 300" className={inputCls} aria-label="Balance in US dollars" />
              <button onClick={() => saveSettings(d.alerts)} className={btnMain}>Save</button>
            </div>
            {saveMsg && <p className="mt-2 text-xs text-muted">{saveMsg}</p>}
          </div>

          <div className="rounded-2xl border border-line bg-panel p-4">
            <p className="text-sm font-semibold">Alerts</p>
            <label className="mt-2 flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked={d.alerts} onChange={(e) => saveSettings(e.target.checked)} className="h-4 w-4 accent-[var(--color-accent)]" />
              Send new signals and results to my phone
            </label>
            <div className="mt-3"><Alerts /></div>
          </div>

          <RecordBox title="Signal record" rec={d.record} note="Every signal ever sent, followed to its stop-loss or target. Before costs." />
          <RecordBox title="Your record" rec={d.my_record} note="Only the signals you said you took." />

          <div className="rounded-2xl border border-line bg-panel p-4">
            <div className="flex items-center justify-between"><p className="text-sm font-semibold">Markets watched</p>
              <button onClick={() => load()} className="rounded-md p-1 text-faint hover:text-text" aria-label="Refresh"><RefreshCw className="h-4 w-4" /></button></div>
            {d.markets.length === 0 ? <p className="mt-2 text-sm text-muted">No market has been studied yet.</p> : (
              <ul className="mt-2 space-y-2.5">
                {d.markets.map((m) => (
                  <li key={m.symbol + m.timeframe} className="text-sm">
                    <p className="flex items-center gap-1.5">{m.proven ? <CheckCircle2 className="h-4 w-4 text-up" /> : <TriangleAlert className="h-4 w-4 text-faint" />}
                      {m.market} <span className="text-xs text-faint">· {TF[m.timeframe] ?? m.timeframe}</span></p>
                    <p className="ml-5 text-xs text-faint">{m.now}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <details className="rounded-2xl border border-line bg-panel p-4 text-sm">
            <summary className="flex cursor-pointer items-center gap-2 font-semibold"><Info className="h-4 w-4 text-accent" />How signals work</summary>
            <ul className="mt-2 space-y-1.5 text-muted">
              <li>They come only from a Market Mind study that proved itself on unseen prices, for the market type right now.</li>
              <li>Unclear markets, big news and old studies mean NO TRADE.</li>
              <li>Enter before the time runs out, and not past the &quot;don&apos;t buy above / sell below&quot; price.</li>
              <li>Always set the stop-loss at your broker. MarketMind can&apos;t see trades you place by hand.</li>
              <li>The record is kept for good; it can&apos;t be changed or deleted.</li>
              <li>This is research, not financial advice. You can lose money.</li>
            </ul>
          </details>
        </aside>
      </div>
    </div>
  );
}
