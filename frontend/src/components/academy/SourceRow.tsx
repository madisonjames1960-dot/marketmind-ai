"use client";
import Link from "next/link";
import { AlertTriangle, FileText, NotebookPen, Sheet, Trash2, MonitorPlay } from "lucide-react";
import { ACTIVE, fmtBytes, statusLabel, type Source } from "@/lib/academy";

export function KindIcon({ kind, className = "h-5 w-5" }: { kind: Source["kind"]; className?: string }) {
  if (kind === "youtube") return <MonitorPlay className={`${className} text-down`} />;
  if (kind === "csv") return <Sheet className={`${className} text-up`} />;
  if (kind === "note") return <NotebookPen className={`${className} text-accent`} />;
  return <FileText className={`${className} text-accent`} />;
}

export function StatusPill({ s }: { s: Source }) {
  const tone = s.status === "ready" ? "border-up/30 bg-up/10 text-up" : s.status === "failed" ? "border-down/30 bg-down/10 text-down"
    : s.status === "needs_transcript" ? "border-warn/30 bg-warn/10 text-warn" : "border-accent/30 bg-accent-soft text-accent";
  return <span className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[11px] ${tone}`}>{statusLabel(s.status)}</span>;
}

export function Progress({ s }: { s: Source }) {
  if (!ACTIVE.includes(s.status)) return null;
  return (
    <div className="mt-2">
      <div className="h-1.5 overflow-hidden rounded-full bg-panel-2"><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${Math.max(4, s.progress)}%` }} /></div>
      <p className="mt-1 text-xs text-muted">{s.step || "Working…"}</p>
    </div>
  );
}

export function SourceRow({ s, onDelete }: { s: Source; onDelete: (s: Source) => void }) {
  const sub = [s.author, s.filename && s.kind !== "note" ? s.filename : null, fmtBytes(s.size_bytes), new Date(s.created_at).toLocaleDateString()]
    .filter(Boolean).join(" · ");
  return (
    <li className="rounded-xl border border-line bg-panel p-3 sm:p-4">
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-panel-2"><KindIcon kind={s.kind} /></div>
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-2">
            <Link href={`/app/academy/${s.id}`} className="min-w-0 font-medium leading-snug hover:text-accent">
              <span className="line-clamp-2 break-words">{s.title}</span>
            </Link>
            <StatusPill s={s} />
          </div>
          <p className="mt-0.5 truncate text-xs text-faint">{sub}</p>
          <Progress s={s} />
          {s.status === "ready" && (
            <p className="mt-1.5 text-xs text-muted">
              {s.has_notes ? "Study notes" : "No notes"} · {s.strategies} {s.strategies === 1 ? "strategy" : "strategies"} · {s.chunks} search {s.chunks === 1 ? "piece" : "pieces"}
            </p>
          )}
          {(s.status === "failed" || s.status === "needs_transcript") && s.error && (
            <p className="mt-1.5 flex gap-1.5 text-xs text-muted"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" />
              <span>{s.error} <Link href={`/app/academy/${s.id}`} className="text-accent hover:underline">{s.status === "needs_transcript" ? "Paste transcript" : "Open"}</Link></span></p>
          )}
        </div>
        <button onClick={() => onDelete(s)} aria-label={`Delete ${s.title}`} title="Delete"
          className="shrink-0 rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-down"><Trash2 className="h-4 w-4" /></button>
      </div>
    </li>
  );
}
