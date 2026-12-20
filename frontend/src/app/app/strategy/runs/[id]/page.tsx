"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Bot, ChevronDown, Info, Lock, TriangleAlert } from "lucide-react";
import { GateList, MoneyChart, MonteCarloChart, RulesView, Stat, VerdictPill, WalkForwardBars } from "@/components/lab/parts";
import { api } from "@/lib/api";
import { ACTIVE_RUN, money, pct, price, r as fmtR, shortDate, useRunDriver, type RunDetail, type RunSummary, type Stats } from "@/lib/lab";

function Card({ title, children, note }: { title: string; children: React.ReactNode; note?: string }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <h2 className="text-base font-semibold">{title}</h2>
      {note && <p className="mt-1 text-xs leading-relaxed text-faint">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function StatsRow({ label, s }: { label: string; s: Stats }) {
  return (
    <tr className="border-t border-line-soft">
      <th scope="row" className="py-2 pr-3 text-left text-xs font-normal text-muted">{label}</th>
      <td className="num py-2 pr-3 text-right">{s.trades}</td>
      <td className={`num py-2 pr-3 text-right ${s.return_pct >= 0 ? "text-up" : "text-down"}`}>{pct(s.return_pct)}</td>
      <td className="num py-2 pr-3 text-right">{s.win_rate_pct === null ? "—" : `${s.win_rate_pct}%`}</td>
      <td className="num py-2 pr-3 text-right">{s.profit_factor ?? "—"}</td>
      <td className="num py-2 text-right text-down">{s.max_drawdown_pct ? `−${s.max_drawdown_pct.toFixed(2)}%` : "0%"}</td>
    </tr>
  );
}

function Trades({ d }: { d: RunDetail }) {
  const [open, setOpen] = useState(false);
  const [n, setN] = useState(50);
  const res = d.results!;
  const list = [...res.trades].reverse();
  return (
    <section className="rounded-2xl border border-line bg-panel">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center justify-between p-4 text-left sm:p-5">
        <span className="text-base font-semibold">Every trade ({res.trades_total.toLocaleString()})</span>
        <ChevronDown className={`h-4 w-4 text-faint transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="border-t border-line-soft p-2 sm:p-4">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-xs">
              <thead className="text-faint"><tr>
                <th className="p-2 text-left font-normal">Opened (UTC)</th><th className="p-2 text-left font-normal">Side</th>
                <th className="p-2 text-right font-normal">Entry</th><th className="p-2 text-right font-normal">Exit</th>
                <th className="p-2 text-right font-normal">Result</th><th className="p-2 text-right font-normal">Costs</th>
                <th className="p-2 text-right font-normal">Money</th><th className="p-2 text-left font-normal">Why it closed</th>
              </tr></thead>
              <tbody>
                {list.slice(0, n).map((t, i) => (
                  <tr key={i} className="border-t border-line-soft">
                    <td className="num whitespace-nowrap p-2">{shortDate(t.entry_time, d.timeframe !== "1day")}</td>
                    <td className={`p-2 ${t.side === "buy" ? "text-up" : "text-down"}`}>{t.side === "buy" ? "Buy" : "Sell"}</td>
                    <td className="num p-2 text-right">{price(t.entry)}</td><td className="num p-2 text-right">{price(t.exit)}</td>
                    <td className={`num p-2 text-right ${t.net_r >= 0 ? "text-up" : "text-down"}`}>{fmtR(t.net_r)}</td>
                    <td className="num p-2 text-right text-faint">{fmtR(-t.cost_r)}</td>
                    <td className={`num p-2 text-right ${t.pnl >= 0 ? "text-up" : "text-down"}`}>{money(t.pnl)}</td>
                    <td className="p-2 text-muted">{t.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {list.length > n && <button onClick={() => setN(n + 100)} className="m-2 rounded-lg border border-line px-3 py-1.5 text-xs hover:border-faint">Show more</button>}
          {res.trades_total > res.trades.length && <p className="p-2 text-xs text-faint">Showing the newest {res.trades.length.toLocaleString()} trades.</p>}
          <p className="p-2 text-xs text-faint">R = the trade&apos;s result measured in stop-loss distances. −1R means the stop-loss was hit.</p>
        </div>
      )}
    </section>
  );
}

export default function RunPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<RunDetail | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<RunDetail>(`/lab/runs/${id}`).then(setD).catch((e) => setErr(e.message)); }, [id]);
  useEffect(load, [load]);
  const onUpdate = useCallback((s: RunSummary) => {
    setD((old) => (old ? { ...old, ...s } : old));
    if (!ACTIVE_RUN.includes(s.status)) load();
  }, [load]);
  useRunDriver(d && ACTIVE_RUN.includes(d.status) ? d : null, onUpdate);

  if (err) return <div className="mx-auto max-w-3xl px-4 py-10"><p className="text-sm text-down">{err}</p><Link href="/app/strategy" className="mt-3 inline-block text-sm text-accent">Back to the Strategy Lab</Link></div>;
  if (!d) return <div className="mx-auto max-w-3xl px-4 py-10 text-sm text-muted">Loading…</div>;
  const s = d.settings, res = d.results;
  const back = d.spec_id ? `/app/strategy/${d.spec_id}` : "/app/strategy";
  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6 lg:py-10">
      <Link href={back} className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-text"><ArrowLeft className="h-4 w-4" />{d.spec_id ? d.strategy_name : "Strategy Lab"}</Link>
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{d.strategy_name}</h1>
        <p className="mt-1 text-sm text-muted">{d.market} · {d.timeframe_label} · started with {money(s.start_money, 0)} · risking {s.risk_pct}% a trade · rules version {s.rules_version}
          {d.tests_of_this_strategy ? ` · test ${d.tests_of_this_strategy > 1 ? `of ${d.tests_of_this_strategy} for this strategy` : "1 of 1"}` : ""}</p>
      </div>

      {ACTIVE_RUN.includes(d.status) && (
        <section className="rounded-2xl border border-accent/30 bg-accent-soft p-4 sm:p-5" aria-live="polite">
          <p className="text-sm font-medium">{d.step || "Working…"}</p>
          <div className="mt-3 h-2 overflow-hidden rounded-full bg-panel-2"><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.max(4, d.progress)}%` }} /></div>
          <p className="mt-2 text-xs text-muted">Keep this page open. The test only moves forward while it&apos;s open; if you leave, it carries on next time you open it.</p>
        </section>
      )}
      {d.status === "failed" && (
        <section className="rounded-2xl border border-down/30 bg-down/10 p-4 sm:p-5">
          <p className="text-sm font-medium text-down">The test didn&apos;t finish</p>
          <p className="mt-1 text-sm text-muted">{d.error}</p>
          <Link href={back} className="mt-3 inline-block text-sm text-accent hover:underline">Change the settings and try again</Link>
        </section>
      )}

      {d.status === "done" && res && (
        <>
          <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
            <div className="flex flex-wrap items-center gap-2"><VerdictPill v={res.verdict.code} />
              <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/30 bg-warn/10 px-2.5 py-1 text-[11px] text-warn"><Lock className="h-3 w-3" />Research only · can&apos;t trade</span></div>
            <p className="mt-3 text-sm leading-relaxed">{res.verdict.text}</p>
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Stat label="Result after costs" value={pct(res.summary.return_pct)} tone={res.summary.return_pct >= 0 ? "up" : "down"} hint={money(res.summary.net_profit)} />
              <Stat label="Trades" value={res.summary.trades.toLocaleString()} hint={`about ${res.trades_per_year} a year`} />
              <Stat label="Won for every $1 lost" value={res.summary.profit_factor === null ? "—" : `$${res.summary.profit_factor.toFixed(2)}`} hint={res.summary.win_rate_pct === null ? undefined : `${res.summary.win_rate_pct}% of trades won`} />
              <Stat label="Biggest drop" value={`−${res.summary.max_drawdown_pct.toFixed(2)}%`} tone="down" hint={`${res.summary.longest_losing_streak} losses in a row at worst`} />
            </div>
            <p className="mt-3 text-xs text-faint">Prices from {shortDate(res.data.tested_from)} to {shortDate(res.data.to)} ({res.data.candles.toLocaleString()} candles; the first {res.data.warmup_candles} only warm up the indicators). Just holding the market over the same time: {pct(res.buy_and_hold_pct)}.</p>
          </section>

          {res.warnings.length > 0 && (
            <ul className="space-y-2">{res.warnings.map((w, i) => (
              <li key={i} className="flex gap-2 rounded-xl border border-warn/30 bg-warn/5 p-3 text-sm text-muted"><TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warn" />{w.replace(/\.\.$/, ".")}</li>
            ))}</ul>
          )}

          <Card title="The four checks"><GateList gates={res.gates} /></Card>

          <Card title="Money over time" note="Your money after each trade closed, starting from the dashed line.">
            <MoneyChart points={res.equity_curve} start={s.start_money} />
          </Card>

          <Card title="Seen and unseen data" note={`The test was split by time. The rules were never adjusted, so the last 30% (from ${shortDate(res.out_of_sample_from)}) shows how they did on prices they weren't shaped around.`}>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[480px] text-sm">
                <thead className="text-xs text-faint"><tr><th className="pb-2 text-left font-normal" /><th className="pb-2 pr-3 text-right font-normal">Trades</th>
                  <th className="pb-2 pr-3 text-right font-normal">Result</th><th className="pb-2 pr-3 text-right font-normal">Won</th>
                  <th className="pb-2 pr-3 text-right font-normal">$ won per $1 lost</th><th className="pb-2 text-right font-normal">Biggest drop</th></tr></thead>
                <tbody>
                  <StatsRow label="All of it" s={res.summary} />
                  <StatsRow label="First 70%" s={res.in_sample} />
                  <StatsRow label="Unseen last 30%" s={res.out_of_sample} />
                  <StatsRow label="Walk-forward pieces" s={res.walk_forward.combined} />
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="Walk-forward test" note={`${res.walk_forward.settings_tried} nearby settings were tried${res.walk_forward.tuned.length ? ` (changing ${res.walk_forward.tuned.map((t) => t.replace(/^period /, "length ")).join(" and ")})` : ""}. Made money in ${res.walk_forward.profitable_windows} of 6 pieces.`}>
            <WalkForwardBars wf={res.walk_forward} />
          </Card>

          {res.monte_carlo && (
            <Card title={`${res.monte_carlo.runs.toLocaleString()} random re-runs (Monte Carlo)`} note="The same trades, drawn again at random (some twice, some not at all). It shows how much of the result could be luck.">
              <MonteCarloChart mc={res.monte_carlo} />
              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
                <Stat label="Chance of losing money" value={`${res.monte_carlo.chance_of_loss_pct}%`} tone={res.monte_carlo.chance_of_loss_pct >= 25 ? "down" : undefined} />
                <Stat label="Bad case (1 in 20)" value={pct(res.monte_carlo.return_pct.worst_5)} hint={`middle case ${pct(res.monte_carlo.return_pct.middle)}`} />
                <Stat label="Biggest drop, bad case" value={`−${res.monte_carlo.max_drawdown_pct.bad_5.toFixed(2)}%`} tone="down" hint={`middle case −${res.monte_carlo.max_drawdown_pct.middle.toFixed(2)}%`} />
                <Stat label="Losses in a row, bad case" value={String(res.monte_carlo.losing_streak.bad_5)} hint={`chance of a 10% drop: ${res.monte_carlo.chance_drop_10_pct}%`} />
              </div>
            </Card>
          )}

          <Card title="Costs">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Stat label="Before costs" value={pct(res.summary.return_without_costs_pct)} />
              <Stat label="After normal costs" value={pct(res.summary.return_pct)} tone={res.summary.return_pct >= 0 ? "up" : "down"} />
              <Stat label="If costs were double" value={pct(res.double_cost_return_pct)} />
              <Stat label="Costs paid" value={money(res.summary.costs_paid)} />
            </div>
            <p className="mt-3 text-xs text-faint">Used: spread {s.spread_pct}% and fees {s.fee_pct}% (in and out together), slippage {s.slippage_pct}% each side{s.overnight_pct ? `, overnight ${s.overnight_pct}% a night` : ", no overnight fee"}.
              {!s.costs_ok && " These are below normal for this market, so the cost check can't pass."} Smallest trade: {s.min_kind === "units" ? `${s.min_value.toLocaleString()} ${s.min_label.includes("ounce") ? "oz" : "units"}` : money(s.min_value)}. No leverage.</p>
            {(res.skipped.too_small > 0 || res.skipped.bad_stop > 0) && (
              <p className="mt-2 text-xs text-muted">Skipped: {res.skipped.too_small} too small for the account{res.skipped.bad_stop ? `, ${res.skipped.bad_stop} with the stop-loss on the wrong side` : ""}.</p>
            )}
          </Card>

          <Trades d={d} />

          {d.rules_plain && (
            <Card title="Rules used in this test">
              <RulesView plain={d.rules_plain} />
              {s.untestable.length > 0 && <p className="mt-3 text-xs text-warn">Tested without: {s.untestable.map((u) => (u.text || u.why).replace(/[.\s]+$/, "")).join("; ")}.</p>}
              {s.assumptions.length > 0 && <p className="mt-2 text-xs text-faint">Assumed: {s.assumptions.map((a) => a.replace(/[.\s]+$/, "")).join("; ")}.</p>}
            </Card>
          )}

          <p className="flex gap-2 rounded-xl border border-line-soft bg-panel-2/60 p-3 text-xs leading-relaxed text-muted"><Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" />{d.disclaimer} Results are in US dollars. Drops are measured when trades close.</p>
          <Link href={`/app/analyst?q=${encodeURIComponent(`Explain my Strategy Lab test of "${d.strategy_name}" on ${d.market} (${d.timeframe_label}) in simple words. Test id: ${d.id}`)}`}
            className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><Bot className="h-4 w-4" />Ask the AI to explain this test</Link>
        </>
      )}
    </div>
  );
}
