"use client";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ChevronDown, Play, TriangleAlert } from "lucide-react";
import { api } from "@/lib/api";
import type { Costs, LabStatus, RulesVersion, RunSummary } from "@/lib/lab";

const field = "w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent";

export function TestSetup({ specId, status, rules }: { specId: string; status: LabStatus; rules: RulesVersion }) {
  const router = useRouter();
  const suggested = rules.suggested?.markets ?? [];
  const [symbol, setSymbol] = useState(suggested[0] ?? "EURUSD");
  const [tf, setTf] = useState(rules.suggested?.timeframe ?? "1day");
  const [source, setSource] = useState<"market" | string>("market");
  const [money, setMoney] = useState(String(status.defaults.start_money));
  const [risk, setRisk] = useState(String(status.defaults.risk_pct));
  const [costs, setCosts] = useState<Costs | null>(null);
  const [minValue, setMinValue] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const market = useMemo(() => status.markets.find((m) => m.symbol === symbol) ?? status.markets[0], [status.markets, symbol]);
  useEffect(() => { setCosts({ ...market.costs }); setMinValue(String(market.min_size.value)); }, [market]);
  const lowered = costs ? (["spread_pct", "fee_pct", "slippage_pct"] as const).some((k) => costs[k] < market.costs[k] - 1e-9) : false;
  const groups = useMemo(() => {
    const g: Record<string, typeof status.markets> = {};
    for (const m of status.markets) (g[m.class_label] ??= []).push(m);
    return g;
  }, [status.markets]);
  const needsTwelve = market.source === "Twelve Data" && source === "market" && !status.twelvedata_connected;

  async function start(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const run = await api<RunSummary>("/lab/runs", { method: "POST", body: {
        spec_id: specId, symbol, timeframe: tf, csv_source_id: source === "market" ? null : source, start_money: Number(money),
        risk_pct: Number(risk), costs, min_value: minValue === "" ? null : Number(minValue), date_from: from || null, date_to: to || null,
      } });
      router.push(`/app/strategy/runs/${run.id}`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }

  const csvFiles = status.csv_files;
  return (
    <form onSubmit={start} className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="block text-sm">
          <span className="font-medium">Market</span>
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)} className={`mt-1.5 ${field}`}>
            {suggested.length > 0 && (
              <optgroup label="Suggested from the strategy">
                {suggested.map((s) => { const m = status.markets.find((x) => x.symbol === s); return m ? <option key={`s${s}`} value={s}>{m.name}</option> : null; })}
              </optgroup>
            )}
            {Object.entries(groups).map(([label, ms]) => (
              <optgroup key={label} label={label}>{ms.map((m) => <option key={m.symbol} value={m.symbol}>{m.name}</option>)}</optgroup>
            ))}
          </select>
          <span className="mt-1 block text-xs text-faint">Prices from {market.source}{source !== "market" ? " (costs and sizes only: prices come from your file)" : ""}.</span>
        </label>
        <div className="block text-sm">
          <span className="font-medium">Prices to test on</span>
          <div className="mt-1.5 flex gap-2">
            <select value={source} onChange={(e) => setSource(e.target.value)} className={`${field} min-w-0 flex-1`} aria-label="Price source">
              <option value="market">Download past prices</option>
              {csvFiles.map((f) => <option key={f.id} value={f.id} disabled={!f.has_original}>Your file: {f.title}{f.has_original ? "" : " (original not kept)"}</option>)}
            </select>
            {source === "market" && (
              <select value={tf} onChange={(e) => setTf(e.target.value)} aria-label="Candle size"
                className="w-28 shrink-0 rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent">
                <option value="1day">Daily</option><option value="4h">4 hours</option><option value="1h">1 hour</option>
              </select>
            )}
          </div>
          <span className="mt-1 block text-xs text-faint">
            {source === "market" ? (tf === "1h" ? "1-hour history is short on free plans (about 10 months for forex)." : tf === "4h" ? "About 3 years of 4-hour candles." : "Many years of daily candles.")
              : "Your CSV file from the Academy. It needs date, open, high, low and close columns."}
          </span>
        </div>
        <label className="block text-sm">
          <span className="font-medium">Starting money (US$)</span>
          <input type="number" min={10} step="any" inputMode="decimal" value={money} onChange={(e) => setMoney(e.target.value)} className={`mt-1.5 ${field} num`} />
          <span className="mt-1 block text-xs text-faint">A larger amount shows how the strategy itself does; your real size shows which trades you could afford.</span>
        </label>
        <label className="block text-sm">
          <span className="font-medium">Risk per trade (%)</span>
          <input type="number" min={0.01} max={status.risk_limit_pct} step="0.01" inputMode="decimal" value={risk} onChange={(e) => setRisk(e.target.value)} className={`mt-1.5 ${field} num`} />
          <span className="mt-1 block text-xs text-faint">Your limit is {status.risk_limit_pct}% (from Settings). No leverage is used.</span>
        </label>
      </div>

      <button type="button" onClick={() => setMore(!more)} aria-expanded={more} className="flex items-center gap-1.5 text-sm text-muted hover:text-text">
        <ChevronDown className={`h-4 w-4 transition ${more ? "rotate-180" : ""}`} />Costs, smallest trade and dates
      </button>
      {more && costs && (
        <div className="space-y-3 rounded-xl border border-line-soft bg-panel-2/40 p-3">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {([["spread_pct", "Spread % (in + out)"], ["fee_pct", "Fees % (in + out)"], ["slippage_pct", "Slippage % (each side)"], ["overnight_pct", "Overnight fee % a night"]] as const).map(([k, l]) => (
              <label key={k} className="block text-xs text-muted">{l}
                <input type="number" min={0} step="0.001" inputMode="decimal" value={costs[k]} onChange={(e) => setCosts({ ...costs, [k]: Number(e.target.value) })}
                  className="num mt-1 w-full rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm text-text outline-none focus:border-accent" />
              </label>
            ))}
          </div>
          <p className="text-xs text-faint">Normal for {market.name}: spread {market.costs.spread_pct}%, fees {market.costs.fee_pct}%, slippage {market.costs.slippage_pct}% each side. Overnight fees differ by broker, so they are off unless you add one.</p>
          {lowered && <p className="flex gap-1.5 text-xs text-warn"><TriangleAlert className="h-4 w-4 shrink-0" />Costs below normal make results look better than real life, so the cost check can&apos;t pass.</p>}
          <label className="block text-xs text-muted">Smallest trade ({market.min_size.kind === "units" ? "units" : "US$"})
            <input type="number" min={0} step="any" value={minValue} onChange={(e) => setMinValue(e.target.value)}
              className="num mt-1 w-40 rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm text-text outline-none focus:border-accent" />
            <span className="mt-1 block text-faint">Usual: {market.min_size.label}.</span>
          </label>
          <div className="flex flex-wrap gap-3">
            <label className="block text-xs text-muted">From (optional)<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="mt-1 block rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm text-text" /></label>
            <label className="block text-xs text-muted">To (optional)<input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="mt-1 block rounded-lg border border-line bg-panel-2 px-2 py-1.5 text-sm text-text" /></label>
          </div>
        </div>
      )}
      {needsTwelve && <p className="text-sm text-warn">This market&apos;s prices need the Twelve Data key, which isn&apos;t set on the server.</p>}
      {err && <p role="alert" className="text-sm text-down">{err}</p>}
      <div><button disabled={busy || needsTwelve || !money || !risk} className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
        <Play className="h-4 w-4" />{busy ? "Starting…" : "Start the test"}
      </button></div>
    </form>
  );
}
