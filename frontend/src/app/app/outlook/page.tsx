"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, CalendarClock, ChevronDown, CircleSlash, ExternalLink, Info, RefreshCw, ShieldCheck, TrendingDown, TrendingUp, X } from "lucide-react";
import { api } from "@/lib/api";
import { useUser } from "@/lib/user";

type Comp = { points: number | null; max: number; why?: string; label?: string };
type Score = { symbol: string; name: string; asset_class: string; total: number | null; coverage_pct: number; bias: string; regime: string | null;
  return_1w_pct: number | null; calendar_week_pct: number | null; return_1m_pct: number | null; last: number; data_time: string; components: Record<string, Comp> };
type Idea = { symbol: string; name: string; market: string; instrument: string; bias: string; score: number; timeframe: string; reference_price: number;
  entry_conditions: string; invalidation: string; stop_area: number; target_area: number; stop_rule: string; target_rule: string;
  expected_cost_pct: number; risk_reward_gross: number; risk_reward_after_costs: number; cost_note: string; supporting_evidence: string[];
  conflicting_evidence: string[]; confidence: { level: string; reason: string }; regime: string; data_timestamp: string; next_step: string };
type Event = { title: string; currency: string; time: string; impact: string; forecast?: string | null; previous?: string | null };
type Report = {
  id: string; kind: string; week_start: string; timezone: string; generated_at: string; opportunity_found: boolean; coverage_pct: number;
  narrative: string | null; narrative_source: string | null;
  overall_conditions: { markets_scored: number; markets_up_1w: number; markets_down_1w: number; regimes: Record<string, number>; high_impact_events_7d: number; average_score: number | null };
  best_categories: { label: string; markets: number; avg_score: number; avg_1w_pct: number; best: string }[];
  momentum_increasing: { symbol: string; name: string; return_1w_pct: number; acceleration: number }[];
  momentum_losing: { symbol: string; name: string; return_1w_pct: number; return_1m_pct: number }[];
  upcoming_events: Event[]; news_summary: { title: string; url: string; publisher: string; age: string; reliability: string }[];
  social_sentiment: { note: string }; scores: Score[]; top_opportunities: Idea[]; no_opportunity_message: string | null;
  markets_to_avoid: { symbol: string; name: string; reasons: string[] }[]; research_priorities: string[];
  risk_allocation: { per_idea_pct: number; max_open_ideas: number; total_pct: number; note: string };
  sources: { name: string; used_for: string; retrieved_at?: string }[]; confidence: { level: string; coverage_pct: number };
  limitations: string[]; invalidated_ideas: { symbol: string; name: string; bias: string; reason: string }[];
  rank_changes: { name: string; from_rank: number; to_rank: number }[]; returns_note: string;
};
type Latest = { report: Report | null; data_ready: number; data_total: number };

const KIND: Record<string, string> = { weekly: "Sunday outlook", refresh: "Monday refresh", daily: "Daily update", manual: "Manual update" };

const f = (n: number | null | undefined, d = 2) => (n === null || n === undefined ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: d }));
const pct = (n: number | null | undefined) => n === null || n === undefined ? <span className="text-faint">—</span>
  : <span className={n > 0 ? "text-up" : n < 0 ? "text-down" : "text-muted"}>{n > 0 ? "+" : ""}{n.toFixed(2)}%</span>;
const local = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

function Section({ title, icon: Icon, children, className = "" }: { title: string; icon?: React.ElementType; children: React.ReactNode; className?: string }) {
  return (
    <section className={`rounded-2xl border border-line bg-panel p-5 ${className}`}>
      <h2 className="mb-3 flex items-center gap-2 text-sm font-medium text-muted">{Icon && <Icon className="h-4 w-4 text-accent" />}{title}</h2>
      {children}
    </section>
  );
}

function BiasChip({ bias }: { bias: string }) {
  if (bias === "long") return <span className="inline-flex items-center gap-1 rounded-full bg-up/15 px-2 py-0.5 text-xs text-up"><TrendingUp className="h-3 w-3" />Long bias</span>;
  if (bias === "short") return <span className="inline-flex items-center gap-1 rounded-full bg-down/15 px-2 py-0.5 text-xs text-down"><TrendingDown className="h-3 w-3" />Short bias</span>;
  return <span className="rounded-full bg-panel-2 px-2 py-0.5 text-xs text-faint">Neutral</span>;
}

function IdeaCard({ idea, rank }: { idea: Idea; rank: number }) {
  const [open, setOpen] = useState(false);
  const conf = idea.confidence.level;
  return (
    <div className="rounded-2xl border border-line bg-gradient-to-b from-panel-2 to-panel p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="num text-xs text-faint">#{rank} · {idea.market}</p>
          <h3 className="mt-1 text-lg font-semibold">{idea.name}</h3>
        </div>
        <div className="text-right">
          <p className="num text-2xl font-semibold text-accent">{idea.score}</p>
          <p className="text-[11px] text-faint">score / 100</p>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        <BiasChip bias={idea.bias} />
        <span className="rounded-full bg-panel-2 px-2 py-0.5 text-xs text-muted">{idea.regime}</span>
        <span className={`rounded-full px-2 py-0.5 text-xs ${conf === "high" ? "bg-up/15 text-up" : conf === "low" ? "bg-down/15 text-down" : "bg-warn/15 text-warn"}`}>Confidence: {conf}</span>
      </div>
      <dl className="mt-4 grid grid-cols-3 gap-2 text-sm">
        {[["Reference", f(idea.reference_price, 6)], ["Stop area", f(idea.stop_area, 6)], ["Target area", f(idea.target_area, 6)]].map(([k, v]) => (
          <div key={k} className="rounded-lg bg-ink/60 px-2.5 py-2"><dt className="text-[11px] text-faint">{k}</dt><dd className="num mt-0.5">{v}</dd></div>
        ))}
      </dl>
      <p className="mt-2 text-xs text-muted">Reward/risk <span className="num text-text">{idea.risk_reward_gross}</span> before costs · <span className="num text-text">{idea.risk_reward_after_costs}</span> after est. costs ({idea.expected_cost_pct}% round trip)</p>
      <div className="mt-4 space-y-2 text-sm">
        <p><span className="text-faint">Timeframe: </span>{idea.timeframe}</p>
        <p><span className="text-faint">Entry conditions: </span>{idea.entry_conditions}</p>
        <p><span className="text-faint">Invalidation: </span>{idea.invalidation}</p>
      </div>
      {idea.conflicting_evidence.length > 0 && (
        <div className="mt-4 rounded-lg border border-warn/25 bg-warn/5 p-3">
          <p className="text-xs font-medium text-warn">Evidence against</p>
          <ul className="mt-1 space-y-1 text-xs text-muted">{idea.conflicting_evidence.map((c) => <li key={c}>• {c}</li>)}</ul>
        </div>
      )}
      <button onClick={() => setOpen(!open)} className="mt-3 inline-flex items-center gap-1 text-xs text-accent">
        <ChevronDown className={`h-3.5 w-3.5 transition ${open ? "rotate-180" : ""}`} />{open ? "Hide" : "Show"} supporting evidence
      </button>
      {open && (
        <ul className="mt-2 space-y-1.5 text-xs text-muted">
          {idea.supporting_evidence.map((e) => <li key={e}>• {e}</li>)}
          <li className="text-faint">{idea.stop_rule}; {idea.target_rule}. {idea.cost_note}</li>
          <li className="text-faint">{idea.confidence.reason}</li>
        </ul>
      )}
      <p className="mt-4 border-t border-line-soft pt-3 text-[11px] leading-relaxed text-faint">Data up to {idea.data_timestamp}. {idea.next_step}</p>
    </div>
  );
}

function ScoreDetail({ symbol, onClose }: { symbol: string; onClose: () => void }) {
  const [d, setD] = useState<{ total: number; coverage_pct: number; bias: string; regime: string | null; components: Record<string, Comp>; inputs: { regime?: { reason?: string } } } | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api<typeof d>(`/outlook/score/${encodeURIComponent(symbol)}`).then(setD).catch((e) => setErr(e.message)); }, [symbol]);
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/60" onClick={onClose} />
      <div className="relative max-h-[85dvh] w-full max-w-lg overflow-y-auto rounded-t-2xl border border-line bg-panel p-5 sm:rounded-2xl">
        <button onClick={onClose} aria-label="Close" className="absolute right-4 top-4 text-muted"><X className="h-5 w-5" /></button>
        <p className="text-xs text-faint">Why this score</p>
        <h3 className="text-lg font-semibold">{symbol}</h3>
        {err && <p className="mt-3 text-sm text-down">{err}</p>}
        {d && (
          <>
            <p className="mt-2 text-sm"><span className="num text-2xl font-semibold text-accent">{d.total}</span> <span className="text-faint">/ 100 · {d.coverage_pct}% of points measured</span></p>
            {d.inputs?.regime?.reason && <p className="mt-1 text-xs text-muted">Mood: {d.regime?.replace("_", " ")} — {d.inputs.regime.reason}</p>}
            <ul className="mt-4 space-y-3">
              {["momentum", "liquidity", "technical", "macro", "sentiment", "volatility", "event_risk"].filter((k) => d.components[k]).map((k) => [k, d.components[k]] as [string, Comp]).map(([k, c]) => (
                <li key={k}>
                  <div className="flex items-center justify-between text-sm"><span>{c.label}</span>
                    <span className="num text-muted">{c.points === null ? "not measured" : `${c.points} / ${c.max}`}</span></div>
                  <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-line">{c.points !== null && <div className="h-full rounded-full bg-accent" style={{ width: `${(c.points / c.max) * 100}%` }} />}</div>
                  <p className="mt-1 text-[11px] text-faint">{c.why}</p>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

export default function OutlookPage() {
  const { user } = useUser();
  const [data, setData] = useState<Latest | null>(null);
  const [err, setErr] = useState("");
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<string>("");
  const [detail, setDetail] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(() => api<Latest>("/outlook/latest").then(setData).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); return () => { if (timer.current) clearTimeout(timer.current); }; }, [load]);

  const run = useCallback(async () => {
    setRunning(true); setErr("");
    try {
      const r = await api<{ built: boolean; message?: string; progress?: { ready: number; total: number; waiting: number } }>("/outlook/run", { method: "POST" });
      if (r.built) { setProgress(""); setRunning(false); await load(); return; }
      if (r.message) { setProgress(r.message); setRunning(false); return; }
      if (r.progress) {
        setProgress(`Loading market data within free limits: ${r.progress.ready} of ${r.progress.total} ready. Continuing automatically in about a minute — keep this page open.`);
        timer.current = setTimeout(run, 20_000);
      }
    } catch (e) { setErr((e as Error).message); setRunning(false); }
  }, [load]);

  const r = data?.report;
  const scores = r ? (showAll ? r.scores : r.scores.slice(0, 15)) : [];

  return (
    <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Weekly Outlook</h1>
          <p className="mt-1 text-sm text-muted">
            {r ? <>Week of {new Date(r.week_start + "T12:00:00").toLocaleDateString(undefined, { day: "numeric", month: "long" })} · {KIND[r.kind]} · built {local(r.generated_at)}</>
               : "Built every Sunday, refreshed Monday, updated daily — for every market, even ones you can't trade yet."}
          </p>
        </div>
        {user.is_owner && (
          <button onClick={run} disabled={running} className="inline-flex items-center gap-2 self-start rounded-xl border border-line bg-panel px-3.5 py-2 text-sm hover:border-faint disabled:opacity-60">
            <RefreshCw className={`h-4 w-4 ${running ? "animate-spin" : ""}`} />{running ? "Working…" : "Update now"}
          </button>
        )}
      </div>
      {progress && <p className="mt-4 rounded-xl border border-accent/30 bg-accent-soft px-4 py-3 text-sm">{progress}</p>}
      {err && <p className="mt-4 rounded-xl border border-down/30 bg-down/10 px-4 py-3 text-sm text-down">{err}</p>}
      {!data && !err && <p className="mt-8 text-sm text-muted">Loading…</p>}

      {data && !r && (
        <div className="mt-8 rounded-2xl border border-line bg-panel p-8 text-center">
          <CalendarClock className="mx-auto h-8 w-8 text-accent" />
          <h2 className="mt-3 text-lg font-semibold">No report yet</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted">The first one is built automatically on Sunday morning.{user.is_owner ? " You can build one now — loading every market takes about 5 minutes on the free data plan." : ""}</p>
          <p className="mt-2 text-xs text-faint">Market data ready: {data.data_ready} of {data.data_total}</p>
        </div>
      )}

      {r && (
        <div className="mt-6 space-y-6">
          {r.no_opportunity_message ? (
            <div className="flex items-start gap-3 rounded-2xl border border-warn/30 bg-warn/5 p-5">
              <CircleSlash className="mt-0.5 h-5 w-5 shrink-0 text-warn" />
              <div><p className="font-medium">{r.no_opportunity_message}</p><p className="mt-1 text-sm text-muted">No market met all the rules this time. That is a normal and useful result.</p></div>
            </div>
          ) : (
            <div>
              <h2 className="mb-3 text-sm font-medium text-muted">Top research ideas</h2>
              <div className="grid gap-4 lg:grid-cols-3">{r.top_opportunities.map((t, i) => <IdeaCard key={t.symbol} idea={t} rank={i + 1} />)}</div>
            </div>
          )}

          {r.invalidated_ideas.length > 0 && (
            <Section title="Ideas no longer valid" icon={AlertTriangle}>
              <ul className="space-y-1.5 text-sm">{r.invalidated_ideas.map((i) => <li key={i.symbol}><span className="font-medium">{i.name}</span> <span className="text-muted">({i.bias}) — {i.reason}</span></li>)}</ul>
            </Section>
          )}

          <Section title="This week in short" icon={Info}>
            <p className="whitespace-pre-line text-sm leading-relaxed">{r.narrative}</p>
            <p className="mt-2 text-[11px] text-faint">{r.narrative_source === "template" ? "Automatic summary from the numbers." : "Written by AI from the numbers below — it cannot change them."}</p>
            <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[["Markets scored", r.overall_conditions.markets_scored], ["Up / down (1 week)", `${r.overall_conditions.markets_up_1w} / ${r.overall_conditions.markets_down_1w}`],
                ["High-impact events", r.overall_conditions.high_impact_events_7d], ["Report confidence", `${r.confidence.level} (${r.confidence.coverage_pct}% measured)`]].map(([k, v]) => (
                <div key={String(k)} className="rounded-lg bg-panel-2 px-3 py-2"><p className="text-[11px] text-faint">{k}</p><p className="num mt-0.5 text-sm">{v}</p></div>
              ))}
            </div>
            {Object.keys(r.overall_conditions.regimes).length > 0 && (
              <div className="mt-3 flex flex-wrap gap-1.5">{Object.entries(r.overall_conditions.regimes).map(([k, v]) => <span key={k} className="rounded-full bg-panel-2 px-2.5 py-1 text-[11px] text-muted">{k}: {v}</span>)}</div>
            )}
          </Section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Best market groups">
              <ul className="divide-y divide-line-soft text-sm">
                {r.best_categories.map((c) => (
                  <li key={c.label} className="flex items-center justify-between py-2"><span>{c.label} <span className="text-xs text-faint">· best: {c.best}</span></span>
                    <span className="num text-xs">score {c.avg_score} · {pct(c.avg_1w_pct)}</span></li>))}
              </ul>
            </Section>
            <Section title="Momentum shifts">
              <p className="text-xs text-faint">Speeding up</p>
              <ul className="mt-1 space-y-1 text-sm">{r.momentum_increasing.length ? r.momentum_increasing.map((m) => <li key={m.symbol} className="flex justify-between"><span>{m.name}</span>{pct(m.return_1w_pct)}</li>) : <li className="text-muted">None stood out.</li>}</ul>
              <p className="mt-3 text-xs text-faint">Turning against the month</p>
              <ul className="mt-1 space-y-1 text-sm">{r.momentum_losing.length ? r.momentum_losing.map((m) => <li key={m.symbol} className="flex justify-between"><span>{m.name}</span><span className="text-xs">{pct(m.return_1w_pct)} vs {pct(m.return_1m_pct)}</span></li>) : <li className="text-muted">None stood out.</li>}</ul>
            </Section>
          </div>

          <Section title="All market scores">
            <p className="mb-3 text-xs text-faint">Tap a market to see exactly why it scored what it did. {r.returns_note}</p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-sm">
                <thead className="text-xs text-faint"><tr><th className="py-2 text-left font-normal">#</th><th className="text-left font-normal">Market</th><th className="text-left font-normal">Score</th><th className="text-left font-normal">Bias</th><th className="hidden text-left font-normal md:table-cell">Mood</th><th className="text-right font-normal">1W</th><th className="text-right font-normal">This week</th><th className="text-right font-normal">1M</th></tr></thead>
                <tbody className="divide-y divide-line-soft">
                  {scores.map((s, i) => (
                    <tr key={s.symbol} onClick={() => setDetail(s.symbol)} className="cursor-pointer hover:bg-panel-2">
                      <td className="num py-2.5 text-faint">{i + 1}</td>
                      <td><p>{s.name}</p><p className="text-[11px] text-faint">{s.symbol}</p></td>
                      <td><div className="flex items-center gap-2"><div className="h-1.5 w-16 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-accent" style={{ width: `${s.total ?? 0}%` }} /></div><span className="num">{s.total}</span></div></td>
                      <td><BiasChip bias={s.bias} /></td>
                      <td className="hidden text-xs text-muted md:table-cell">{s.regime ?? "—"}</td>
                      <td className="text-right text-xs">{pct(s.return_1w_pct)}</td><td className="text-right text-xs">{pct(s.calendar_week_pct)}</td><td className="text-right text-xs">{pct(s.return_1m_pct)}</td>
                    </tr>))}
                </tbody>
              </table>
            </div>
            {r.scores.length > 15 && <button onClick={() => setShowAll(!showAll)} className="mt-3 text-xs text-accent">{showAll ? "Show top 15" : `Show all ${r.scores.length}`}</button>}
          </Section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Upcoming events (your time)" icon={CalendarClock}>
              {r.upcoming_events.length === 0 ? <p className="text-sm text-muted">No high or medium impact events found.</p> : (
                <ul className="divide-y divide-line-soft text-sm">
                  {r.upcoming_events.slice(0, 14).map((e) => (
                    <li key={e.time + e.title + e.currency} className="flex items-start justify-between gap-3 py-2">
                      <div><p><span className={`mr-1.5 inline-block h-2 w-2 rounded-full ${e.impact === "High" ? "bg-down" : "bg-warn"}`} />{e.currency} · {e.title}</p>
                        {(e.forecast || e.previous) && <p className="text-[11px] text-faint">Forecast {e.forecast ?? "—"} · previous {e.previous ?? "—"}</p>}</div>
                      <span className="shrink-0 text-xs text-muted">{local(e.time)}</span>
                    </li>))}
                </ul>)}
            </Section>
            <Section title="Markets to avoid" icon={AlertTriangle}>
              <ul className="space-y-1.5 text-sm">{r.markets_to_avoid.slice(0, 12).map((a) => <li key={a.symbol}><span>{a.name}</span> <span className="text-xs text-muted">— {a.reasons.join(", ")}</span></li>)}</ul>
            </Section>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Research priorities"><ul className="space-y-1.5 text-sm">{r.research_priorities.map((p) => <li key={p}>• {p}</li>)}</ul></Section>
            <Section title="Suggested risk" icon={ShieldCheck}>
              <p className="text-sm">At most <span className="num">{r.risk_allocation.per_idea_pct}%</span> of your account per idea, <span className="num">{r.risk_allocation.max_open_ideas}</span> at a time — total <span className="num">{r.risk_allocation.total_pct}%</span>.</p>
              <p className="mt-1 text-xs text-muted">{r.risk_allocation.note}</p>
            </Section>
          </div>

          <Section title="News behind this report">
            <ul className="divide-y divide-line-soft">{r.news_summary.length === 0 ? <li className="text-sm text-muted">No news was available.</li> : r.news_summary.map((n) => (
              <li key={n.url} className="py-2"><a href={n.url} target="_blank" rel="noopener noreferrer nofollow" className="flex gap-2 text-sm hover:text-accent"><span className="flex-1">{n.title}</span><ExternalLink className="h-3.5 w-3.5 text-faint" /></a>
                <p className="text-[11px] text-faint">{n.publisher} · {n.age} · {n.reliability}</p></li>))}</ul>
            <p className="mt-3 text-xs text-faint">Social media: {r.social_sentiment.note}</p>
          </Section>

          <Section title="Sources, confidence and limits">
            <ul className="space-y-1 text-xs text-muted">{r.sources.map((s) => <li key={s.name}>• {s.name} — {s.used_for}</li>)}</ul>
            <p className="mt-3 text-xs font-medium text-warn">Limitations</p>
            <ul className="mt-1 space-y-1 text-xs text-muted">{r.limitations.map((l) => <li key={l}>• {l}</li>)}</ul>
          </Section>
        </div>
      )}
      {detail && <ScoreDetail symbol={detail} onClose={() => setDetail(null)} />}
    </div>
  );
}
