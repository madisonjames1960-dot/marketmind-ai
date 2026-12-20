"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, CheckCircle2, CircleAlert, ExternalLink, FileUp, Info, Link2, NotebookPen, Search, MonitorPlay } from "lucide-react";
import { SourceRow, KindIcon } from "@/components/academy/SourceRow";
import { StrategyCard } from "@/components/academy/StrategyCard";
import { api } from "@/lib/api";
import { useUser } from "@/lib/user";
import {
  ACTIVE, uploadFile, useProcessor, type AcademyStatus, type SearchHit, type Source, type Strategy,
} from "@/lib/academy";

type Tab = "library" | "strategies" | "search";
type AddMode = "youtube" | "file" | "text";

function Chip({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] ${ok ? "border-up/30 bg-up/10 text-up" : "border-warn/30 bg-warn/10 text-warn"}`}>
      {ok ? <CheckCircle2 className="h-3 w-3" /> : <CircleAlert className="h-3 w-3" />}{children}
    </span>
  );
}

function AddPanel({ status, onAdded }: { status: AcademyStatus | null; onAdded: (s: Source) => void }) {
  const { user } = useUser();
  const [mode, setMode] = useState<AddMode>("youtube");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [pct, setPct] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const maxMb = status?.max_file_mb ?? 25;
  const directMb = status?.direct_upload_mb ?? 4;
  const store = status?.file_store_connected ?? false;

  async function addVideo(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try { onAdded(await api<Source>("/academy/sources/youtube", { method: "POST", body: { url } })); setUrl(""); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  async function addText(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try { onAdded(await api<Source>("/academy/sources/text", { method: "POST", body: { title, text } })); setTitle(""); setText(""); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  async function addFile(file: File | undefined) {
    if (!file) return;
    setErr("");
    const ext = file.name.toLowerCase().split(".").pop() ?? "";
    if (!["pdf", "txt", "md", "markdown", "csv"].includes(ext)) { setErr("Use a PDF, TXT, MD or CSV file."); return; }
    if (file.size > maxMb * 1024 * 1024) { setErr(`This file is bigger than ${maxMb} MB.`); return; }
    if (file.size > directMb * 1024 * 1024 && !store) { setErr(`Files over ${directMb} MB need the private file store, which isn't connected yet.`); return; }
    setBusy(true); setPct(0);
    try { onAdded(await uploadFile(file, user.id, directMb, store, setPct)); }
    catch (e) { setErr((e as Error).message || "The upload didn't work. Please try again."); }
    finally { setBusy(false); setPct(null); if (fileRef.current) fileRef.current.value = ""; }
  }

  const tabs: [AddMode, string, React.ReactNode][] = [
    ["youtube", "YouTube link", <MonitorPlay key="y" className="h-4 w-4" />], ["file", "Upload file", <FileUp key="f" className="h-4 w-4" />],
    ["text", "Paste text", <NotebookPen key="t" className="h-4 w-4" />],
  ];
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5" aria-label="Add to your library">
      <div className="grid grid-cols-3 gap-1 rounded-xl bg-panel-2 p-1" role="tablist">
        {tabs.map(([m, label, icon]) => (
          <button key={m} role="tab" aria-selected={mode === m} onClick={() => { setMode(m); setErr(""); }}
            className={`flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-xs sm:text-sm ${mode === m ? "bg-panel text-text shadow" : "text-muted hover:text-text"}`}>
            {icon}<span className="truncate">{label}</span>
          </button>
        ))}
      </div>

      {mode === "youtube" && (
        <form onSubmit={addVideo} className="mt-4">
          <label htmlFor="yt" className="text-sm font-medium">Video link</label>
          <div className="mt-1.5 flex flex-col gap-2 sm:flex-row">
            <input id="yt" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://www.youtube.com/watch?v=…" inputMode="url"
              className="min-w-0 flex-1 rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" />
            <button disabled={busy || url.trim().length < 5} className="rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
              {busy ? "Checking…" : "Add video"}</button>
          </div>
          <p className="mt-2 text-xs text-faint">Public videos only. Google&apos;s AI watches it through YouTube&apos;s official route (free up to about 8 hours of video a day). If it can&apos;t, you can paste the transcript.</p>
        </form>
      )}

      {mode === "file" && (
        <div className="mt-4">
          <label onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); addFile(e.dataTransfer.files[0]); }}
            className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-4 py-8 text-center ${drag ? "border-accent bg-accent-soft" : "border-line bg-panel-2/50 hover:border-faint"}`}>
            <FileUp className="h-6 w-6 text-accent" />
            <span className="text-sm">{busy ? (pct !== null && pct < 100 ? `Uploading… ${pct}%` : "Reading the file…") : "Choose a file or drop it here"}</span>
            <span className="text-xs text-faint">PDF, TXT, MD or CSV · up to {store ? maxMb : directMb} MB</span>
            <input ref={fileRef} type="file" accept=".pdf,.txt,.md,.markdown,.csv,application/pdf,text/plain,text/markdown,text/csv" className="sr-only"
              disabled={busy} onChange={(e) => addFile(e.target.files?.[0])} />
          </label>
          <p className="mt-2 text-xs text-faint">
            {store ? "Your original file is kept in a private store only you can use. " : `The private file store isn't connected yet, so files are limited to ${directMb} MB and originals aren't kept. `}
            Scanned PDFs (pictures of pages) are read by the AI.
          </p>
        </div>
      )}

      {mode === "text" && (
        <form onSubmit={addText} className="mt-4 space-y-3">
          <div>
            <label htmlFor="nt" className="text-sm font-medium">Title</label>
            <input id="nt" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} placeholder="e.g. My London breakout rules"
              className="mt-1.5 w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" />
          </div>
          <div>
            <label htmlFor="nx" className="text-sm font-medium">Your notes, strategy or a transcript</label>
            <textarea id="nx" value={text} onChange={(e) => setText(e.target.value)} rows={6} maxLength={300000}
              placeholder="Write it in your own words: which market, timeframe, when you enter, when you exit, where the stop-loss goes, how much you risk…"
              className="mt-1.5 w-full resize-y rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" />
            <p className="mt-1 text-right text-xs text-faint num">{text.length.toLocaleString()} / 300,000</p>
          </div>
          <button disabled={busy || !title.trim() || text.trim().length < 20} className="rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
            {busy ? "Saving…" : "Add to library"}</button>
        </form>
      )}
      {err && <p role="alert" className="mt-3 text-sm text-down">{err}</p>}
    </section>
  );
}

function SearchPanel() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<{ results: SearchHit[]; mode: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function go(e: React.FormEvent) {
    e.preventDefault();
    if (!q.trim()) return;
    setBusy(true); setErr("");
    try { setRes(await api(`/academy/search?q=${encodeURIComponent(q)}`)); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  return (
    <section className="space-y-4">
      <form onSubmit={go} className="flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-faint" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. where should the stop-loss go?" aria-label="Search your library"
            className="w-full rounded-xl border border-line bg-panel py-2.5 pl-9 pr-3 text-sm outline-none focus:border-accent" />
        </div>
        <button disabled={busy || !q.trim()} className="rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">{busy ? "…" : "Search"}</button>
      </form>
      {err && <p className="text-sm text-down">{err}</p>}
      {res && (
        <div>
          <p className="text-xs text-faint">Searched by {res.mode}. {res.results.length} {res.results.length === 1 ? "passage" : "passages"} found.</p>
          <ul className="mt-3 space-y-3">
            {res.results.map((h, i) => (
              <li key={i} className="rounded-xl border border-line bg-panel p-3 sm:p-4">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                  <KindIcon kind={h.source_kind} className="h-4 w-4" />
                  <Link href={`/app/academy/${h.source_id}`} className="font-medium text-text hover:text-accent">{h.source_title}</Link>
                  {h.location && (h.link
                    ? <a href={h.link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">at {h.location}<ExternalLink className="h-3 w-3" /></a>
                    : <span className="text-faint">{h.location}</span>)}
                </div>
                <p className="mt-2 whitespace-pre-line text-sm leading-relaxed text-muted">{h.excerpt}</p>
              </li>
            ))}
          </ul>
          {res.results.length === 0 && <p className="mt-3 text-sm text-muted">Nothing in your library matches that yet.</p>}
        </div>
      )}
    </section>
  );
}

export default function AcademyPage() {
  const [tab, setTab] = useState<Tab>("library");
  const [status, setStatus] = useState<AcademyStatus | null>(null);
  const [sources, setSources] = useState<Source[] | null>(null);
  const [specs, setSpecs] = useState<Strategy[] | null>(null);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    api<Source[]>("/academy/sources").then(setSources).catch((e) => setErr(e.message));
    api<AcademyStatus>("/academy/status").then(setStatus).catch(() => {});
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (tab === "strategies") api<Strategy[]>("/academy/strategies").then(setSpecs).catch((e) => setErr(e.message));
  }, [tab]);

  const onUpdate = useCallback((s: Source) => setSources((all) => all?.map((x) => (x.id === s.id ? { ...x, ...s } : x)) ?? all), []);
  useProcessor(sources ?? [], onUpdate);

  async function remove(s: Source) {
    if (!confirm(`Delete "${s.title}"? Its notes, strategies and stored file will be deleted too. This can't be undone.`)) return;
    try {
      await api(`/academy/sources/${s.id}`, { method: "DELETE" });
      setSources((all) => all?.filter((x) => x.id !== s.id) ?? all);
    } catch (e) { alert((e as Error).message); }
  }

  const working = (sources ?? []).some((s) => ACTIVE.includes(s.status));
  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><BookOpen className="h-5 w-5 text-accent" /></div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Academy</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted">Your private trading library. Add videos, PDFs and notes. MarketMind writes study notes, pulls out strategies and makes everything searchable for you and the AI.</p>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {status && <Chip ok={status.ai_connected}>{status.ai_connected ? "AI connected" : "AI not connected: notes off, word search only"}</Chip>}
        {status && <Chip ok={status.file_store_connected}>{status.file_store_connected ? `File store connected · up to ${status.max_file_mb} MB` : `File store not connected · files up to ${status.direct_upload_mb} MB`}</Chip>}
      </div>

      <p className="mt-4 flex gap-2 rounded-xl border border-line-soft bg-panel-2/60 p-3 text-xs leading-relaxed text-muted">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-accent" />
        <span>The AI reads your library when you ask it something. It doesn&apos;t change or retrain the AI model. Strategies found here are <span className="text-text">research only and can&apos;t trade</span>. Test them in the <Link href="/app/strategy" className="text-accent hover:underline">Strategy Lab</Link>. A test that passes can be switched on in Trading to suggest paper or demo trades.</span>
      </p>

      <div className="mt-6"><AddPanel status={status} onAdded={(s) => { setSources((all) => [s, ...(all ?? [])]); setTab("library"); }} /></div>

      <div className="mt-8 flex gap-1 border-b border-line-soft" role="tablist">
        {([["library", "Library"], ["strategies", "Strategies"], ["search", "Search"]] as [Tab, string][]).map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t ? "border-accent text-text" : "border-transparent text-muted hover:text-text"}`}>{label}</button>
        ))}
      </div>

      <div className="mt-5">
        {err && <p className="mb-3 text-sm text-down">{err}</p>}
        {tab === "library" && (
          sources === null ? <p className="text-sm text-muted">Loading your library…</p> :
          sources.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-line p-8 text-center">
              <Link2 className="mx-auto h-6 w-6 text-faint" />
              <p className="mt-3 text-sm text-muted">Your library is empty. Add a YouTube link, a PDF or your own notes above.</p>
            </div>
          ) : (
            <>
              {working && <p className="mb-3 text-xs text-muted">Keep this page open while it works. If you leave, it carries on next time you open the Academy.</p>}
              <ul className="space-y-3">{sources.map((s) => <SourceRow key={s.id} s={s} onDelete={remove} />)}</ul>
            </>
          )
        )}
        {tab === "strategies" && (
          specs === null ? <p className="text-sm text-muted">Loading strategies…</p> :
          specs.length === 0 ? <p className="rounded-2xl border border-dashed border-line p-8 text-center text-sm text-muted">No strategies yet. When a video, PDF or note describes one, it appears here as a form you can check and complete.</p> :
          <div className="space-y-4">{specs.map((s) => <StrategyCard key={s.id} spec={s} showSource onChange={(n) => setSpecs((all) => all?.map((x) => (x.id === n.id ? n : x)) ?? all)} />)}</div>
        )}
        {tab === "search" && <SearchPanel />}
      </div>
    </div>
  );
}
