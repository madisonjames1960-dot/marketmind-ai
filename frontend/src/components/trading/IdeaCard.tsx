"use client";
import { useCallback, useEffect, useState } from "react";
import { Check as CheckIcon, X } from "lucide-react";
import { api } from "@/lib/api";
import { price } from "@/lib/signals";
import type { Idea, Trade } from "@/lib/trading";
import { Checks, Confirm, MoneyBadge } from "@/components/trading/parts";

type Got = Idea & { signal?: { strategy: string; proof: { this_type?: { trades?: number | null; win_rate_pct?: number | null; mean_r?: number | null } } } | null };

const STATUS: Record<Idea["status"], string> = {
  waiting: "Waiting for your tap", approved: "Approved", placed: "Placed", failed: "Failed", rejected: "Rejected",
  expired: "Ran out (prices move, so ask again)", blocked: "Blocked by the safety checks",
};

/** A trade the chat got ready. Nothing is placed until the user taps Approve (and, for real money, confirms). */
export function IdeaCard({ id }: { id: string }) {
  const [p, setP] = useState<Got | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [placed, setPlaced] = useState<Trade | null>(null);
  const load = useCallback(() => api<{ proposal: Got }>(`/trading/proposals/${id}`).then((r) => setP(r.proposal)).catch((e) => setErr(e.message)), [id]);
  useEffect(() => { load(); }, [load]);

  async function decide(kind: "approve" | "reject") {
    setBusy(true); setErr("");
    try {
      const r = await api<{ proposal: Got; position?: Trade | null }>(`/trading/proposals/${id}/${kind}`, { method: "POST" });
      setP((old) => ({ ...(old ?? r.proposal), ...r.proposal }));
      if (r.position) setPlaced(r.position);
      window.dispatchEvent(new Event("mm:mode-changed"));
    } catch (e) { setErr((e as Error).message); await load(); } finally { setBusy(false); setConfirm(false); }
  }

  if (err && !p) return <p className="mt-3 rounded-xl border border-line bg-panel-2 p-3 text-sm text-muted">{err}</p>;
  if (!p) return <p className="mt-3 text-sm text-faint">Loading the trade…</p>;
  const buy = p.side === "buy";
  const waiting = p.status === "waiting";
  const t = p.signal?.proof?.this_type;
  return (
    <div className={`mt-3 rounded-2xl border p-4 ${waiting ? "border-accent/40 bg-panel" : "border-line bg-panel/70"}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-semibold"><span className={buy ? "text-up" : "text-down"}>{buy ? "BUY" : "SELL"}</span> {p.market}</p>
        <div className="flex items-center gap-2"><MoneyBadge m={p.money} /><span className="text-xs text-faint">{p.account}</span></div>
      </div>
      <div className="num mt-3 grid grid-cols-3 gap-2 text-center text-sm">
        <div className="rounded-lg bg-panel-2 p-2"><p className="text-[11px] text-faint">Price</p>{price(p.entry_price)}</div>
        <div className="rounded-lg bg-panel-2 p-2"><p className="text-[11px] text-faint">Stop-loss</p><span className="text-down">{price(p.stop_loss)}</span></div>
        <div className="rounded-lg bg-panel-2 p-2"><p className="text-[11px] text-faint">Take-profit</p><span className="text-up">{price(p.take_profit)}</span></div>
      </div>
      <p className="mt-2 text-sm text-muted">
        {p.risk_amount !== null ? <>Risk if the stop-loss is hit: <span className="num text-text">{p.risk_amount.toFixed(2)} {p.currency}</span> ({p.risk_pct}%). </> : null}
        {p.signal ? <>From {p.signal.strategy}{t?.trades ? `, proven on ${t.trades} unseen trades (wins ${t.win_rate_pct ?? "—"}%)` : ""}.</> : null}
      </p>
      {p.status === "blocked" && <div className="mt-2"><Checks checks={p.checks} open /></div>}
      <p className={`mt-3 text-xs ${waiting ? "text-accent" : "text-faint"}`}>{placed ? `Placed: ${placed.status === "open" ? "the trade is open with its stop-loss" : "the order is on its way"}.` : STATUS[p.status]}</p>
      {err && <p className="mt-2 text-sm text-down">{err}</p>}
      {waiting && (
        <div className="mt-3 flex gap-2">
          <button disabled={busy} onClick={() => (p.money === "real" ? setConfirm(true) : decide("approve"))}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50 sm:flex-none">
            <CheckIcon className="h-4 w-4" />{busy ? "Working…" : "Approve"}</button>
          <button disabled={busy} onClick={() => decide("reject")}
            className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl border border-line px-4 py-2.5 text-sm hover:border-faint disabled:opacity-50 sm:flex-none">
            <X className="h-4 w-4" />Reject</button>
        </div>
      )}
      {confirm && (
        <Confirm title="Place a REAL money trade?" confirmLabel="Yes, place it" danger busy={busy} onConfirm={() => decide("approve")} onCancel={() => setConfirm(false)}>
          <p>{buy ? "Buy" : "Sell"} {p.market} on {p.account}, with the stop-loss at {price(p.stop_loss)}. The safety checks run again with a fresh price first.</p>
        </Confirm>
      )}
    </div>
  );
}
