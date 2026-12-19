"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, ArrowLeft, Bot, ChevronDown, ExternalLink, RotateCcw, Search, ShieldAlert, Trash2 } from "lucide-react";
import { KindIcon, Progress, StatusPill } from "@/components/academy/SourceRow";
import { StrategyCard } from "@/components/academy/StrategyCard";
import { api } from "@/lib/api";
import { ACTIVE, fmtBytes, useProcessor, youtubeAt, type SearchHit, type Source, type SourceDetail } from "@/lib/academy";

type Item = { text?: string; indicator?: string; settings?: string; claim?: string; why?: string; where?: string | null };

function Where({ w, url }: { w?: string | null; url: string | null }) {
  if (!w) return null;
  const m = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/.exec(w);
  if (url && m) {
    const secs = m[3] ? +m[1] * 3600 + +m[2] * 60 + +m[3] : +m[1] * 60 + +m[2];
    return <a href={youtubeAt(url, secs) ?? url} target="_blank" rel="noopener noreferrer" className="ml-1.5 whitespace-nowrap text-xs text-accent hover:underline">{w}</a>;
  }
  return <span className="ml-1.5 whitespace-nowrap text-xs text-faint">{/^\d+$/.test(w) ? `p. ${w}` : w}</span>;
}

function NoteList({ title, items, url, render }: { title: string; items: Item[]; url: string | null; render: (i: Item) => React.ReactNode }) {
  if (!items?.length) return null;
  return (
    <section>
      <h3 className="text-sm font-semibold">{title}</h3>
      <ul className="mt-2 space-y-1.5">
        {items.map((it, i) => <li key={i} className="flex gap-2 text-sm leading-relaxed text-muted"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-faint" /><span>{render(it)}<Where w={it.where} url={url} /></span></li>)}
      </ul>
    </section>
  );
}

function TextView({ d }: { d: SourceDetail }) {
  const [open, setOpen] = useState(false);
  const lines = useMemo(() => (open ? d.text.split("\n") : []), [open, d.text]);
  if (!d.text) return null;
  return (
    <section className="rounded-2xl border border-line bg-panel">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center justify-between px-4 py-3 text-left sm:px-5">
        <span className="text-sm font-medium">{d.kind === "youtube" ? "Transcript" : d.kind === "csv" ? "Data summary" : "Full text"}
          <span className="ml-2 text-xs font-normal text-faint">{d.text_chars.toLocaleString()} characters</span></span>
        <ChevronDown className={`h-4 w-4 text-muted transition ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="max-h-[60vh] overflow-y-auto border-t border-line-soft px-4 py-3 text-sm leading-relaxed text-muted sm:px-5">
          {lines.map((l, i) => {
            const m = /^\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s?(.*)$/.exec(l);
            if (m && d.url) {
              const p = m[1].split(":").map(Number);
              const secs = p.length === 3 ? p[0] * 3600 + p[1] * 60 + p[2] : p[0] * 60 + p[1];
              return <p key={i} className="py-0.5"><a href={youtubeAt(d.url, secs) ?? d.url} target="_blank" rel="noopener noreferrer" className="num mr-2 text-xs text-accent hover:underline">{m[1]}</a>{m[2]}</p>;
            }
            if (/^\[Page \d+\]$/.test(l)) return <p key={i} className="mt-3 text-xs font-medium uppercase tracking-wide text-faint">{l.slice(1, -1)}</p>;
            return <p key={i} className="whitespace-pre-wrap py-0.5">{l}</p>;
          })}
          {d.text_truncated && <p className="mt-3 text-xs text-faint">Only the first part is shown here. All of it is searchable.</p>}
        </div>
      )}
    </section>
  );
}

export default function SourcePage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [d, setD] = useState<SourceDetail | null>(null);
  const [err, setErr] = useState("");
  const [transcript, setTranscript] = useState("");
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SearchHit[] | null>(null);

  const load = useCallback(() => api<SourceDetail>(`/academy/sources/${id}`).then(setD).catch((e) => setErr(e.message)), [id]);
  useEffect(() => { load(); }, [load]);

  const list = useMemo(() => (d ? [d as Source] : []), [d]);
  const onUpdate = useCallback((s: Source) => {
    setD((cur) => (cur ? { ...cur, ...s } : cur));
    if (!ACTIVE.includes(s.status)) load();
  }, [load]);
  useProcessor(list, onUpdate);

  async function act(fn: () => Promise<unknown>) {
    setBusy(true); setErr("");
    try { await fn(); await load(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  async function remove() {
    if (!d || !confirm(`Delete "${d.title}"? Its notes, strategies and stored file will be deleted too. This can't be undone.`)) return;
    act(async () => { await api(`/academy/sources/${id}`, { method: "DELETE" }); router.replace("/app/academy"); });
  }

  async function searchHere(e: React.FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    try { setHits((await api<{ results: SearchHit[] }>(`/academy/search?q=${encodeURIComponent(q)}&source_id=${id}`)).results); }
    catch (e) { setErr((e as Error).message); }
  }

  if (!d) {
    return <div className="mx-auto max-w-4xl px-4 py-10 sm:px-6">{err ? <p className="text-sm text-down">{err}</p> : <p className="text-sm text-muted">Loading…</p>}
      <Link href="/app/academy" className="mt-4 inline-flex items-center gap-2 text-sm text-muted hover:text-text"><ArrowLeft className="h-4 w-4" />Academy</Link></div>;
  }

  const n = d.notes;
  const sub = [d.author, d.filename && d.kind !== "note" ? d.filename : null, fmtBytes(d.size_bytes), d.pages ? `${d.pages} pages` : null,
    `added ${new Date(d.created_at).toLocaleDateString()}`].filter(Boolean).join(" · ");
  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6 lg:py-10">
      <Link href="/app/academy" className="inline-flex items-center gap-2 text-sm text-muted hover:text-text"><ArrowLeft className="h-4 w-4" />Academy</Link>

      <header className="flex items-start gap-3">
        <div className="mt-1 flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-panel-2"><KindIcon kind={d.kind} /></div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h1 className="min-w-0 break-words text-xl font-semibold tracking-tight sm:text-2xl">{d.title}</h1>
            <StatusPill s={d} />
          </div>
          <p className="mt-1 text-xs text-faint">{sub}</p>
          {d.url && <a href={d.url} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 text-xs text-accent hover:underline">Open on YouTube<ExternalLink className="h-3 w-3" /></a>}
          <Progress s={d} />
        </div>
      </header>

      {err && <p role="alert" className="text-sm text-down">{err}</p>}

      {d.status === "needs_transcript" && (
        <section className="rounded-2xl border border-warn/30 bg-warn/5 p-4 sm:p-5">
          <p className="flex gap-2 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />{d.error}</p>
          <p className="mt-2 text-xs text-muted">On YouTube, open the video&apos;s description, tap <span className="text-text">Show transcript</span>, then copy it all and paste it here. Times like 0:42 are kept.</p>
          <textarea value={transcript} onChange={(e) => setTranscript(e.target.value)} rows={7} maxLength={300000} aria-label="Transcript"
            className="mt-3 w-full resize-y rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" placeholder="0:00 Hello traders…" />
          <div className="mt-3 flex flex-wrap gap-2">
            <button disabled={busy || transcript.trim().length < 50} onClick={() => act(() => api(`/academy/sources/${id}/transcript`, { method: "POST", body: { text: transcript } }))}
              className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">Use this transcript</button>
            <button disabled={busy} onClick={() => act(() => api(`/academy/sources/${id}/retry`, { method: "POST" }))}
              className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><RotateCcw className="h-4 w-4" />Try reading the video again</button>
          </div>
        </section>
      )}

      {d.status === "failed" && (
        <section className="rounded-2xl border border-down/30 bg-down/5 p-4 sm:p-5">
          <p className="flex gap-2 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-down" />{d.error}</p>
          <button disabled={busy} onClick={() => act(() => api(`/academy/sources/${id}/retry`, { method: "POST" }))}
            className="mt-3 inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><RotateCcw className="h-4 w-4" />Try again</button>
        </section>
      )}

      {[d.partial_reason, d.notes_error, d.embed_error, d.original_note].filter(Boolean).map((m, i) => (
        <p key={i} className="flex gap-2 rounded-xl border border-warn/30 bg-warn/5 p-3 text-xs text-muted"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />{m}</p>
      ))}

      {n?.summary && (
        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="text-sm font-semibold">Summary</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">{n.summary}</p>
          {d.notes_by && <p className="mt-3 text-[11px] text-faint">{d.notes_by === "code" ? "Worked out by code from the file." : `Written by AI (${d.notes_by}) from this source only. Check anything important against the original.`}</p>}
          {d.status === "ready" && (
            <Link href={`/app/analyst?q=${encodeURIComponent(`Using my Academy source "${d.title}", what are the most important lessons for a beginner? Cite where each comes from.`)}`}
              className="mt-4 inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><Bot className="h-4 w-4" />Ask the AI about this</Link>
          )}
        </section>
      )}

      {n && n.unsupported_claims?.length > 0 && (
        <section className="rounded-2xl border border-down/30 bg-down/5 p-4 sm:p-5">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><ShieldAlert className="h-4 w-4 text-down" />Claims without proof</h2>
          <p className="mt-1 text-xs text-muted">These are said as if they were fact, but no proof is shown. Don&apos;t rely on them.</p>
          <ul className="mt-3 space-y-2">
            {n.unsupported_claims.map((c, i) => (
              <li key={i} className="text-sm"><span className="text-text">&ldquo;{c.claim}&rdquo;</span><Where w={c.where} url={d.url} />
                {c.why && <span className="block text-xs text-muted">{c.why}</span>}</li>
            ))}
          </ul>
        </section>
      )}

      {d.strategy_specs.length > 0 && (
        <section className="space-y-4">
          <h2 className="text-base font-semibold">Strategies found ({d.strategy_specs.length})</h2>
          {d.strategy_specs.map((s) => (
            <StrategyCard key={s.id} spec={s} onChange={(nw) => setD((cur) => cur ? { ...cur, strategy_specs: cur.strategy_specs.map((x) => (x.id === nw.id ? nw : x)) } : cur)} />
          ))}
        </section>
      )}

      {n && !n.data_profile && (
        <section className="grid gap-6 rounded-2xl border border-line bg-panel p-4 sm:p-5 md:grid-cols-2">
          <NoteList title="Key ideas" items={n.key_ideas} url={d.url} render={(i) => i.text} />
          <NoteList title="Trading rules" items={n.trading_rules} url={d.url} render={(i) => i.text} />
          <NoteList title="Indicator settings" items={n.indicator_settings} url={d.url} render={(i) => <><span className="text-text">{i.indicator}</span>{i.settings ? `: ${i.settings}` : ""}</>} />
          <NoteList title="Entry and exit" items={n.entry_exit_logic} url={d.url} render={(i) => i.text} />
          <NoteList title="Risk principles" items={n.risk_principles} url={d.url} render={(i) => i.text} />
          {n.markets_mentioned?.length > 0 && <section><h3 className="text-sm font-semibold">Markets mentioned</h3><p className="mt-2 text-sm text-muted">{n.markets_mentioned.join(", ")}</p></section>}
        </section>
      )}

      {d.status === "ready" && d.chunks > 0 && (
        <section className="space-y-3">
          <form onSubmit={searchHere} className="flex gap-2">
            <div className="relative min-w-0 flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search inside this source" aria-label="Search inside this source"
                className="w-full rounded-xl border border-line bg-panel py-2.5 pl-9 pr-3 text-sm outline-none focus:border-accent" />
            </div>
            <button disabled={!q.trim()} className="rounded-xl border border-line px-4 py-2.5 text-sm hover:border-faint disabled:opacity-50">Search</button>
          </form>
          {hits && (hits.length === 0 ? <p className="text-sm text-muted">No matching passage.</p> : (
            <ul className="space-y-2">{hits.map((h, i) => (
              <li key={i} className="rounded-xl border border-line bg-panel p-3 text-sm text-muted">
                {h.location && (h.link ? <a href={h.link} target="_blank" rel="noopener noreferrer" className="mb-1 inline-block text-xs text-accent hover:underline">at {h.location}</a>
                  : <span className="mb-1 block text-xs text-faint">{h.location}</span>)}
                <p className="whitespace-pre-line leading-relaxed">{h.excerpt}</p>
              </li>))}</ul>
          ))}
        </section>
      )}

      <TextView d={d} />

      <div className="flex flex-wrap gap-2 border-t border-line-soft pt-5">
        {d.status === "ready" && (
          <button disabled={busy} onClick={() => act(() => api(`/academy/sources/${id}/retry`, { method: "POST" }))}
            className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><RotateCcw className="h-4 w-4" />Redo notes and search</button>
        )}
        <button disabled={busy} onClick={remove} className="inline-flex items-center gap-2 rounded-xl border border-down/40 px-4 py-2 text-sm text-down hover:bg-down/10"><Trash2 className="h-4 w-4" />Delete</button>
        {d.original_kept && <span className="self-center text-xs text-faint">The original file is kept privately.</span>}
      </div>
    </div>
  );
}
