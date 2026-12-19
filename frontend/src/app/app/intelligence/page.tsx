"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, ExternalLink, Newspaper, RefreshCw, Search, ShieldAlert, X } from "lucide-react";
import { api } from "@/lib/api";

type Market = {
  symbol: string; name: string; asset_class: string; sub_class: string | null; venue: string | null; data_source: string | null;
  quote_currency: string | null; trading_hours: string | null; can_research: boolean; can_trade: boolean; trade_status: string; notes: string | null;
};
type Quote = {
  price?: number | null; change_pct?: number | null; change_period?: string; high?: number | null; low?: number | null; spread_pct?: number | null;
  data_time?: string | null; retrieved_at?: string; source?: string; from_cache?: boolean; stale?: boolean; stale_reason?: string;
  error?: string; not_configured?: boolean; pending?: boolean; unavailable?: boolean;
};
type Detail = {
  market: Market; quote: Quote;
  measurements: Record<string, number | string | boolean | null> & { error?: string };
  candles: { t: string; c: number }[];
};
type NewsItem = { title: string; url: string; publisher: string; age: string; excerpt: string; reliability: string };
type Sources = Record<string, boolean>;

const SOURCE_NAMES: Record<string, string> = { twelvedata: "Twelve Data", finnhub: "Finnhub", coinbase: "Coinbase", tavily: "Web search", reddit: "Reddit" };

function fmt(n: number | null | undefined, cls?: string) {
  if (n === null || n === undefined) return "—";
  const d = n >= 1000 ? 2 : n >= 1 ? (cls === "forex" ? 4 : 2) : n >= 0.01 ? 4 : 8;
  return n.toLocaleString(undefined, { minimumFractionDigits: cls === "forex" ? d : Math.min(d, 2), maximumFractionDigits: d });
}
function pct(n: number | null | undefined) {
  if (n === null || n === undefined) return <span className="text-faint">—</span>;
  return <span className={n > 0 ? "text-up" : n < 0 ? "text-down" : "text-muted"}>{n > 0 ? "+" : ""}{n.toFixed(2)}%</span>;
}
function ago(iso?: string | null) {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (isNaN(s)) return iso;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400 * 2) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString();
}

function Spark({ data }: { data: { c: number }[] }) {
  if (data.length < 2) return null;
  const w = 600, h = 140, vals = data.map((d) => d.c), min = Math.min(...vals), max = Math.max(...vals), span = max - min || 1;
  const pts = vals.map((v, i) => `${(i / (vals.length - 1)) * w},${h - ((v - min) / span) * (h - 10) - 5}`).join(" ");
  const up = vals[vals.length - 1] >= vals[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-36 w-full" preserveAspectRatio="none" role="img" aria-label="Price chart">
      <defs><linearGradient id="g" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={up ? "#3fb68b" : "#e5675c"} stopOpacity=".25" /><stop offset="1" stopColor="#000" stopOpacity="0" /></linearGradient></defs>
      <polygon points={`0,${h} ${pts} ${w},${h}`} fill="url(#g)" />
      <polyline points={pts} fill="none" stroke={up ? "#3fb68b" : "#e5675c"} strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function QuoteCell({ q, cls }: { q?: Quote; cls: string }) {
  if (!q) return <span className="text-faint">…</span>;
  if (q.price === undefined || q.price === null) {
    return <span className="text-xs text-faint">{q.pending ? "Next refresh" : q.not_configured ? "Key needed" : q.unavailable ? "No data source" : "Unavailable"}</span>;
  }
  return <span className="num">{fmt(q.price, cls)}</span>;
}

function DetailPanel({ symbol, onClose }: { symbol: string; onClose: () => void }) {
  const [d, setD] = useState<Detail | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { setD(null); api<Detail>(`/markets/detail/${encodeURIComponent(symbol)}`).then(setD).catch((e) => setErr(e.message)); }, [symbol]);
  const m = d?.measurements;
  const rows: [string, React.ReactNode][] = m && !m.error && m.enough_data ? [
    ["1 week", pct(m.return_1w_pct as number)], ["1 month", pct(m.return_1m_pct as number)], ["3 months", pct(m.return_3m_pct as number)],
    ["Volatility (yearly)", m.volatility_annual_pct != null ? `${m.volatility_annual_pct}%` : "—"],
    ["Avg daily range", m.avg_daily_range_pct != null ? `${m.avg_daily_range_pct}%` : "—"],
    ["Trend", <span key="t" className={m.trend === "up" ? "text-up" : m.trend === "down" ? "text-down" : "text-warn"}>{String(m.trend ?? "—")}</span>],
    ["Place in 1-month range", m.position_in_1m_range_pct != null ? `${m.position_in_1m_range_pct}%` : "—"],
  ] : [];
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative h-full w-full max-w-lg overflow-y-auto border-l border-line bg-panel p-5 sm:p-6">
        <button onClick={onClose} aria-label="Close" className="absolute right-4 top-4 rounded-md p-1.5 text-muted hover:bg-panel-2"><X className="h-5 w-5" /></button>
        {err && <p className="text-sm text-down">{err}</p>}
        {!d && !err && <p className="text-sm text-muted">Loading…</p>}
        {d && (
          <>
            <p className="text-xs uppercase tracking-wider text-faint">{d.market.symbol} · {d.market.venue}</p>
            <h2 className="mt-1 text-xl font-semibold">{d.market.name}</h2>
            {d.quote.price != null ? (
              <div className="mt-3 flex items-baseline gap-3">
                <span className="num text-3xl font-semibold">{fmt(d.quote.price, d.market.asset_class)}</span>
                <span className="text-sm">{pct(d.quote.change_pct)}</span>
                <span className="text-xs text-faint">{d.quote.change_period}</span>
              </div>
            ) : <p className="mt-3 text-sm text-warn">{d.quote.error}</p>}
            {d.quote.source && <p className="mt-1 text-xs text-faint">{d.quote.source} · data time {d.quote.data_time ? ago(d.quote.data_time) : "unknown"}{d.quote.stale && " · last known price"}</p>}

            <div className="mt-5 rounded-xl border border-line-soft bg-ink/50 p-2"><Spark data={d.candles} /></div>
            {d.candles.length > 0 && <p className="mt-1 text-[11px] text-faint">Daily closes, last {d.candles.length} sessions</p>}

            <h3 className="mt-6 text-sm font-medium">Measurements</h3>
            {m?.error ? <p className="mt-2 text-sm text-warn">{String(m.error)}</p> : rows.length === 0 ? <p className="mt-2 text-sm text-muted">Not enough history yet.</p> : (
              <dl className="mt-3 grid grid-cols-2 gap-2">
                {rows.map(([k, v]) => <div key={k} className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">{k}</dt><dd className="num mt-0.5 text-sm">{v}</dd></div>)}
              </dl>
            )}
            <p className="mt-2 text-[11px] leading-relaxed text-faint">Calculated by code from daily prices. These are measurements, not advice. Scores arrive with the Weekly Outlook (Phase 3).</p>

            <h3 className="mt-6 text-sm font-medium">Can I trade it?</h3>
            <div className="mt-2 space-y-2 text-sm">
              <p className="flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${d.market.can_research ? "bg-up" : "bg-faint"}`} />Research: {d.market.can_research ? "Yes" : "No data source yet"}</p>
              <p className="flex items-start gap-2"><span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-faint" />Trade: {d.market.trade_status}</p>
              {d.market.trading_hours && <p className="text-xs text-faint">Hours: {d.market.trading_hours}</p>}
              {d.market.notes && <p className="text-xs text-warn">{d.market.notes}</p>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function MemeChecker() {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ found: boolean; match_note?: string | null; token?: Record<string, string | number | null>; risk?: { risk_level: string; red_flags: string[]; notes: string[] } } | null>(null);
  const [err, setErr] = useState("");
  async function run(e: React.FormEvent) {
    e.preventDefault();
    if (q.trim().length < 2) return;
    setBusy(true); setErr(""); setRes(null);
    try { setRes(await api(`/research/meme?q=${encodeURIComponent(q.trim())}`)); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const t = res?.token, r = res?.risk;
  const lvl = r?.risk_level;
  return (
    <section className="rounded-2xl border border-line bg-panel p-5">
      <div className="flex items-center gap-2 text-sm text-muted"><ShieldAlert className="h-4 w-4 text-accent" />Meme coin safety check</div>
      <p className="mt-1 text-xs text-faint">Name, symbol or contract address. Checks liquidity, age, trading pattern and the contract (honeypot, minting, taxes, holders).</p>
      <form onSubmit={run} className="mt-3 flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. BONK or a contract address" maxLength={120}
          className="min-w-0 flex-1 rounded-xl border border-line bg-panel-2 px-3.5 py-2.5 text-sm outline-none focus:border-accent" />
        <button disabled={busy} className="rounded-xl bg-accent px-4 text-sm font-medium text-white disabled:opacity-50">{busy ? "Checking…" : "Check"}</button>
      </form>
      {err && <p className="mt-3 text-sm text-down">{err}</p>}
      {res && !res.found && <p className="mt-3 text-sm text-muted">No trading pairs found.</p>}
      {t && r && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-medium">{String(t.name)} <span className="text-muted">({String(t.symbol)}) · {String(t.chain)}</span></p>
            <span className={`rounded-full px-2.5 py-1 text-xs ${lvl === "high" ? "bg-down/15 text-down" : lvl === "elevated" ? "bg-warn/15 text-warn" : "bg-panel-2 text-muted"}`}>Risk: {lvl}</span>
          </div>
          <dl className="grid grid-cols-3 gap-2 text-xs">
            {[["Price", `$${fmt(t.price_usd as number)}`], ["Liquidity", t.liquidity_usd != null ? `$${Number(t.liquidity_usd).toLocaleString()}` : "—"],
              ["24h volume", t.volume_24h_usd != null ? `$${Number(t.volume_24h_usd).toLocaleString()}` : "—"]].map(([k, v]) => (
              <div key={k} className="rounded-lg bg-panel-2 px-2.5 py-2"><dt className="text-faint">{k}</dt><dd className="num mt-0.5 text-sm">{v}</dd></div>))}
          </dl>
          {r.red_flags.length > 0 && <ul className="space-y-1.5 text-sm">{r.red_flags.map((f) => <li key={f} className="flex gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />{f}</li>)}</ul>}
          {res?.match_note && <p className="rounded-lg border border-warn/25 bg-warn/5 px-3 py-2 text-xs text-warn">{res.match_note}</p>}
          {r.notes.map((n) => <p key={n} className="text-xs text-faint">{n}</p>)}
          {t.token_address && <p className="break-all text-[11px] text-faint">Contract: {String(t.token_address)}</p>}
        </div>
      )}
    </section>
  );
}

function NewsPanel() {
  const [cat, setCat] = useState("general");
  const [data, setData] = useState<{ available: boolean; note?: string; items: NewsItem[] } | null>(null);
  useEffect(() => { setData(null); api<{ available: boolean; note?: string; items: NewsItem[] }>(`/research/news?category=${cat}`).then(setData).catch((e) => setData({ available: false, note: e.message, items: [] })); }, [cat]);
  return (
    <section className="rounded-2xl border border-line bg-panel p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm text-muted"><Newspaper className="h-4 w-4 text-accent" />Financial news</div>
        <div className="flex gap-1 rounded-lg bg-panel-2 p-1 text-xs">
          {["general", "forex", "crypto"].map((c) => (
            <button key={c} onClick={() => setCat(c)} className={`rounded-md px-2.5 py-1 capitalize ${cat === c ? "bg-accent-soft text-text" : "text-muted"}`}>{c}</button>))}
        </div>
      </div>
      {!data && <p className="mt-4 text-sm text-muted">Loading…</p>}
      {data && !data.available && <p className="mt-4 text-sm text-warn">{data.note}</p>}
      {data?.available && (
        <ul className="mt-4 divide-y divide-line-soft">
          {data.items.slice(0, 10).map((n) => (
            <li key={n.url} className="py-3">
              <a href={n.url} target="_blank" rel="noopener noreferrer nofollow" className="group flex gap-2">
                <span className="flex-1 text-sm leading-snug group-hover:text-accent">{n.title}</span>
                <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0 text-faint" />
              </a>
              <p className="mt-1 text-[11px] text-faint">{n.publisher} · {n.age} · <span className="text-muted">{n.reliability}</span></p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function IntelligencePage() {
  const [markets, setMarkets] = useState<Market[]>([]);
  const [classes, setClasses] = useState<Record<string, string>>({});
  const [sources, setSources] = useState<Sources>({});
  const [cls, setCls] = useState("crypto");
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    api<{ markets: Market[]; asset_classes: Record<string, string>; sources: Sources }>("/markets")
      .then((d) => { setMarkets(d.markets); setClasses(d.asset_classes); setSources(d.sources); }).catch((e) => setErr(e.message));
  }, []);

  const load = useCallback(async (c: string) => {
    setLoading(true); setErr("");
    try {
      const d = await api<{ quotes: Record<string, Quote> }>(`/markets/quotes?asset_class=${c}`);
      setQuotes((q) => ({ ...q, ...d.quotes }));
    } catch (e) { setErr((e as Error).message); } finally { setLoading(false); }
  }, []);
  useEffect(() => { load(cls); }, [cls, load]);

  const rows = useMemo(() => markets.filter((m) => m.asset_class === cls && (!filter || `${m.symbol} ${m.name}`.toLowerCase().includes(filter.toLowerCase()))), [markets, cls, filter]);
  const pending = rows.some((m) => quotes[m.symbol]?.pending);
  const missing = Object.entries(sources).filter(([k, v]) => !v && SOURCE_NAMES[k]).map(([k]) => SOURCE_NAMES[k]);

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Market Intelligence</h1>
          <p className="mt-1 text-sm text-muted">Every market we cover — researched whether or not you have an account that can trade it.</p>
        </div>
        <button onClick={() => load(cls)} disabled={loading} className="inline-flex items-center gap-2 self-start rounded-xl border border-line bg-panel px-3.5 py-2 text-sm hover:border-faint disabled:opacity-50">
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>

      {missing.length > 0 && (
        <p className="mt-4 rounded-xl border border-warn/25 bg-warn/5 px-4 py-3 text-sm text-warn">
          Not connected yet: {missing.join(", ")}. Markets using these show &ldquo;Key needed&rdquo; until the free key is added.
        </p>
      )}
      {err && <p className="mt-4 rounded-xl border border-down/30 bg-down/10 px-4 py-3 text-sm text-down">{err}</p>}

      <div className="mt-6 flex gap-1 overflow-x-auto rounded-xl border border-line bg-panel p-1">
        {Object.entries(classes).map(([k, v]) => (
          <button key={k} onClick={() => setCls(k)} className={`shrink-0 rounded-lg px-3.5 py-2 text-sm ${cls === k ? "bg-accent-soft text-text" : "text-muted hover:text-text"}`}>{v}</button>
        ))}
      </div>

      <div className="mt-4 flex items-center gap-2 rounded-xl border border-line bg-panel px-3">
        <Search className="h-4 w-4 text-faint" />
        <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter markets" className="w-full bg-transparent py-2.5 text-sm outline-none placeholder:text-faint" />
      </div>
      {pending && <p className="mt-2 text-xs text-faint">Some prices load in small groups to stay within the free data limit. Tap Refresh in a minute for the rest.</p>}

      <div className="mt-3 overflow-hidden rounded-2xl border border-line">
        <table className="w-full text-sm">
          <thead className="bg-panel-2 text-xs text-faint">
            <tr>
              <th className="px-4 py-3 text-left font-normal">Market</th>
              <th className="px-4 py-3 text-right font-normal">Price</th>
              <th className="px-4 py-3 text-right font-normal">Change</th>
              <th className="hidden px-4 py-3 text-right font-normal md:table-cell">Day range</th>
              <th className="hidden px-4 py-3 text-right font-normal lg:table-cell">Updated</th>
              <th className="hidden px-4 py-3 text-right font-normal sm:table-cell">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line-soft bg-panel">
            {rows.map((m) => {
              const q = quotes[m.symbol];
              return (
                <tr key={m.symbol} onClick={() => m.can_research && setOpen(m.symbol)} className={m.can_research ? "cursor-pointer hover:bg-panel-2" : "opacity-60"}>
                  <td className="px-4 py-3">
                    <p className="font-medium">{m.name}</p>
                    <p className="text-xs text-faint">{m.symbol}{m.sub_class ? ` · ${m.sub_class}` : ""}</p>
                  </td>
                  <td className="px-4 py-3 text-right"><QuoteCell q={q} cls={m.asset_class} />{q?.stale && <p className="text-[10px] text-warn">last known</p>}</td>
                  <td className="px-4 py-3 text-right">{q?.price != null ? pct(q.change_pct) : ""}</td>
                  <td className="num hidden px-4 py-3 text-right text-xs text-muted md:table-cell">{q?.low != null && q?.high != null ? `${fmt(q.low, m.asset_class)} – ${fmt(q.high, m.asset_class)}` : "—"}</td>
                  <td className="hidden px-4 py-3 text-right text-xs text-faint lg:table-cell">{q?.retrieved_at ? ago(q.retrieved_at) : ""}</td>
                  <td className="hidden px-4 py-3 text-right sm:table-cell">
                    <span className="rounded-full bg-panel-2 px-2 py-0.5 text-[11px] text-muted">{m.can_research ? "Research" : "No data"}</span>
                    <span className="ml-1 rounded-full bg-panel-2 px-2 py-0.5 text-[11px] text-faint">Trade: no</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-faint">Tap a market for its chart and measurements. &ldquo;Trade: no&rdquo; until a broker account is connected (Phase 6).</p>

      <div className="mt-8 grid gap-4 lg:grid-cols-2">
        <NewsPanel />
        <MemeChecker />
      </div>

      {open && <DetailPanel symbol={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
