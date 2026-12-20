"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CircleAlert, Link2, Loader2, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { type Portfolio, type Trade, ago, money, price } from "@/lib/brokers";

function Stat({ label, value, tone, sub }: { label: string; value: string; tone?: string; sub?: string }) {
  return (
    <div className="rounded-2xl border border-line bg-panel p-4">
      <p className="text-xs text-faint">{label}</p>
      <p className={`num mt-1 text-xl font-semibold sm:text-2xl ${tone ?? ""}`}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-faint">{sub}</p>}
    </div>
  );
}

const plTone = (v: number | null | undefined) => (v ?? 0) < 0 ? "text-down" : (v ?? 0) > 0 ? "text-up" : "";

export default function PortfolioPage() {
  const [p, setP] = useState<Portfolio | null>(null);
  const [trades, setTrades] = useState<Trade[] | null>(null);
  const [account, setAccount] = useState("");
  const [syncing, setSyncing] = useState(false);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    api<Portfolio>("/portfolio").then(setP).catch((e) => setErr(e.message));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    api<{ trades: Trade[] }>(`/portfolio/history${account ? `?account_id=${account}` : ""}`).then((r) => setTrades(r.trades)).catch(() => setTrades([]));
  }, [account, p]);

  async function syncAll() {
    if (!p) return;
    setSyncing(true);
    await Promise.allSettled(p.accounts.filter((a) => ["binance", "bybit", "okx"].includes(a.provider) && a.status === "connected")
      .map((a) => api(`/connections/${a.id}/sync`, { method: "POST" })));
    setSyncing(false); load();
  }

  if (err) return <p className="px-6 py-10 text-sm text-down">{err}</p>;
  if (!p) return <p className="flex items-center gap-2 px-6 py-10 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>;

  if (p.accounts.length === 0) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6 lg:py-10">
        <h1 className="text-2xl font-semibold tracking-tight">Portfolio</h1>
        <div className="mt-6 rounded-2xl border border-dashed border-line p-8 text-center">
          <Link2 className="mx-auto h-8 w-8 text-accent" />
          <p className="mt-3 font-medium">Nothing to show yet</p>
          <p className="mt-1 text-sm text-muted">Connect a broker, an exchange or a paper account first. MarketMind never shows made-up balances.</p>
          <Link href="/app/connections" className="mt-4 inline-block rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong">Go to Connections</Link>
        </div>
      </div>
    );
  }

  const live = p.accounts.filter((a) => a.summary && a.status !== "disabled");
  return (
    <div className="mx-auto max-w-5xl space-y-5 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Portfolio</h1>
          <p className="mt-1 text-sm text-muted">All your accounts together, in US dollars. Stablecoins count as dollars.</p>
        </div>
        <button onClick={syncAll} disabled={syncing} className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-accent disabled:opacity-50">
          <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} />Refresh exchanges
        </button>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Total equity" value={money(p.totals.equity)} sub={`${live.length} account(s)`} />
        <Stat label="Real money" value={money(p.real_money_equity)} tone={p.real_money_equity ? "" : "text-faint"} />
        <Stat label="Demo + paper" value={money(p.demo_equity + p.paper_equity)} tone="text-muted" />
        <Stat label="Open profit/loss" value={money(p.totals.unrealized_pl)} tone={plTone(p.totals.unrealized_pl)} sub={`Margin used ${money(p.totals.margin_used)}`} />
      </div>

      {(p.issues.length > 0 || p.left_out_of_total.length > 0) && (
        <section className="rounded-2xl border border-warn/30 bg-warn/5 p-4" aria-label="Things to check">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-warn"><CircleAlert className="h-4 w-4" />Things to check</h2>
          <ul className="mt-2 space-y-1 text-sm text-muted">
            {p.issues.map((i) => <li key={i}>• {i}</li>)}
            {p.left_out_of_total.map((i) => <li key={i}>• Not in the total: {i}</li>)}
          </ul>
        </section>
      )}

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <h2 className="font-semibold">Open positions <span className="text-sm font-normal text-faint">({p.positions.length})</span></h2>
        <p className="mt-0.5 text-xs text-faint">Everything open at your brokers, including trades you placed yourself. A missing stop-loss is shown in orange.</p>
        {p.positions.length === 0 ? <p className="mt-3 text-sm text-muted">No open positions.</p> : (
          <>
            <ul className="mt-3 space-y-2 md:hidden">
              {p.positions.map((x, i) => (
                <li key={i} className="rounded-xl bg-panel-2 p-3 text-sm">
                  <div className="flex justify-between"><span className="font-medium">{x.symbol} <span className={x.side === "long" ? "text-up" : "text-down"}>{x.side}</span></span>
                    <span className={`num ${plTone(x.unrealized_pl)}`}>{money(x.unrealized_pl, x.currency)}</span></div>
                  <p className="mt-1 text-xs text-faint">{x.account} · size {price(x.quantity)} · entry {price(x.entry_price)} · now {price(x.mark_price)}</p>
                  <p className={`mt-0.5 text-xs ${x.stop_loss ? "text-faint" : "text-warn"}`}>Stop-loss {x.stop_loss ? price(x.stop_loss) : "none"}{x.take_profit ? ` · target ${price(x.take_profit)}` : ""}</p>
                </li>
              ))}
            </ul>
            <div className="mt-3 hidden overflow-x-auto md:block">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-faint"><tr>
                  {["Market", "Account", "Side", "Size", "Entry", "Now", "Stop-loss", "Open P/L"].map((h) => <th key={h} className="pb-2 pr-3 font-normal">{h}</th>)}
                </tr></thead>
                <tbody>
                  {p.positions.map((x, i) => (
                    <tr key={i} className="border-t border-line-soft">
                      <td className="py-2 pr-3 font-medium">{x.symbol}</td>
                      <td className="py-2 pr-3 text-muted">{x.account}{x.environment === "live" ? "" : <span className="text-faint"> (demo)</span>}</td>
                      <td className={`py-2 pr-3 ${x.side === "long" ? "text-up" : "text-down"}`}>{x.side}</td>
                      <td className="num py-2 pr-3">{price(x.quantity)}</td>
                      <td className="num py-2 pr-3">{price(x.entry_price)}</td>
                      <td className="num py-2 pr-3">{price(x.mark_price)}</td>
                      <td className={`num py-2 pr-3 ${x.stop_loss ? "" : "text-warn"}`}>{x.stop_loss ? price(x.stop_loss) : "none"}</td>
                      <td className={`num py-2 pr-3 ${plTone(x.unrealized_pl)}`}>{money(x.unrealized_pl, x.currency)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="font-semibold">Accounts</h2>
          <ul className="mt-3 space-y-2">
            {p.accounts.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-3 rounded-xl bg-panel-2 px-3 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="truncate font-medium">{a.label} <span className="text-xs font-normal text-faint">{a.provider === "paper" ? "paper" : a.environment === "live" ? "real" : "demo"}</span></p>
                  <p className={`text-xs ${a.stale ? "text-warn" : "text-faint"}`}>{a.status === "connected" ? `Updated ${ago(a.last_sync_at)}` : a.status === "disabled" ? "Paused" : "Not connected yet"}</p>
                </div>
                <span className="num shrink-0">{a.summary ? money(a.summary.equity, a.currency ?? "USD") : "—"}</span>
              </li>
            ))}
          </ul>
          <Link href="/app/connections" className="mt-3 inline-block text-sm text-accent hover:underline">Manage connections →</Link>
        </section>

        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="font-semibold">What your crypto money is in</h2>
          {p.exposure.length === 0 ? <p className="mt-3 text-sm text-muted">No exchange balances yet. (MT5 and paper accounts are shown as cash.)</p> : (
            <ul className="mt-3 space-y-2.5">
              {p.exposure.map((e) => (
                <li key={e.asset} className="text-sm">
                  <div className="flex justify-between"><span>{e.asset}</span><span className="num text-muted">{money(e.value_usd)} · {e.share_pct}%</span></div>
                  <div className="mt-1 h-1.5 rounded-full bg-panel-2"><div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(2, e.share_pct)}%` }} /></div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold">Recent history</h2>
          <select value={account} onChange={(e) => setAccount(e.target.value)} aria-label="Filter by account"
            className="rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm outline-none focus:border-accent">
            <option value="">All accounts</option>
            {p.accounts.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
        </div>
        <p className="mt-0.5 text-xs text-faint">Copied from your brokers. Exchanges only let keys read recent fills. Deposits and withdrawals are never counted as profit.</p>
        {trades === null ? <p className="mt-3 text-sm text-faint">Loading…</p> : trades.length === 0 ? <p className="mt-3 text-sm text-muted">No history yet.</p> : (
          <ul className="mt-3 divide-y divide-line-soft text-sm">
            {trades.slice(0, 60).map((t, i) => (
              <li key={i} className="flex items-center justify-between gap-3 py-2">
                <div className="min-w-0">
                  <p className="truncate">{t.kind === "trade" ? <>{t.symbol} <span className="text-muted">{t.side}</span>{t.quantity ? <span className="num text-faint"> {price(t.quantity)} @ {price(t.price)}</span> : null}</>
                    : <span className="text-muted">{t.kind === "deposit" ? "Deposit" : "Withdrawal"}</span>}</p>
                  <p className="text-xs text-faint">{t.account} · {new Date(t.executed_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
                    {t.fee ? ` · fee ${price(t.fee)} ${t.fee_currency ?? ""}` : ""}</p>
                </div>
                {t.realized_pl !== null && <span className={`num shrink-0 ${plTone(t.realized_pl)}`}>{money(t.realized_pl, t.pl_currency ?? "USD")}</span>}
              </li>
            ))}
          </ul>
        )}
      </section>
      <p className="text-center text-xs text-faint">{p.note}</p>
    </div>
  );
}
