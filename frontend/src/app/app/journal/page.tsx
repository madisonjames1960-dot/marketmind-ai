"use client";
import { useCallback, useEffect, useState } from "react";
import { Loader2, Lock } from "lucide-react";
import { api } from "@/lib/api";

type Entry = { id: number; kind: string; message: string; account: string | null; created_at: string };

const KINDS: Record<string, { label: string; tone: string }> = {
  idea: { label: "Idea", tone: "text-accent" }, risk_passed: { label: "Risk passed", tone: "text-up" }, risk_blocked: { label: "Blocked", tone: "text-down" },
  approved: { label: "Approved", tone: "text-up" }, declined: { label: "Declined", tone: "text-faint" }, queued: { label: "Queued", tone: "text-muted" },
  filled: { label: "Placed", tone: "text-up" }, closed: { label: "Closed", tone: "text-text" }, rejected: { label: "Broker refused", tone: "text-down" },
  failed: { label: "Failed", tone: "text-down" }, unknown: { label: "Unclear", tone: "text-warn" }, closed_for_safety: { label: "Closed for safety", tone: "text-warn" },
  expired: { label: "Expired", tone: "text-faint" }, emergency_stop: { label: "Emergency stop", tone: "text-down" }, resumed: { label: "Resumed", tone: "text-up" },
  stop_missing: { label: "Stop missing", tone: "text-warn" }, close_failed: { label: "Close failed", tone: "text-down" }, close_queued: { label: "Close queued", tone: "text-muted" },
  trading_on: { label: "Trading on", tone: "text-up" }, trading_off: { label: "Trading off", tone: "text-muted" }, live_on: { label: "REAL MONEY on", tone: "text-down" },
  strategy_on: { label: "Strategy on", tone: "text-up" }, strategy_off: { label: "Strategy off", tone: "text-muted" }, settings: { label: "Settings", tone: "text-muted" },
};
const FILTERS = [["", "Everything"], ["filled", "Placed"], ["closed", "Closed"], ["risk_blocked", "Blocked"], ["emergency_stop", "Emergency stops"]] as const;

export default function JournalPage() {
  const [rows, setRows] = useState<Entry[] | null>(null);
  const [kind, setKind] = useState("");
  const [more, setMore] = useState(false);
  const load = useCallback((before?: number) => {
    api<{ entries: Entry[] }>(`/journal?limit=100${kind ? `&kind=${kind}` : ""}${before ? `&before=${before}` : ""}`).then((r) => {
      setRows((old) => (before && old ? [...old, ...r.entries] : r.entries)); setMore(r.entries.length === 100);
    }).catch(() => setRows([]));
  }, [kind]);
  useEffect(() => { setRows(null); load(); }, [load]);
  return (
    <div className="mx-auto max-w-4xl space-y-4 px-4 py-6 sm:px-6 lg:py-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Journal</h1>
        <p className="mt-1 flex items-center gap-1.5 text-sm text-muted"><Lock className="h-3.5 w-3.5" />Every idea, risk decision, approval, order and close. It can&apos;t be edited or deleted — not even by MarketMind.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {FILTERS.map(([k, l]) => <button key={k} onClick={() => setKind(k)} className={`rounded-full border px-3 py-1 text-xs ${kind === k ? "border-accent bg-accent/10 text-accent" : "border-line"}`}>{l}</button>)}
      </div>
      {rows === null ? <p className="flex items-center gap-2 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>
        : rows.length === 0 ? <p className="rounded-2xl border border-dashed border-line p-8 text-center text-sm text-muted">Nothing here yet. Trade ideas and everything that happens to them will appear here.</p> : (
          <ol className="divide-y divide-line-soft rounded-2xl border border-line bg-panel">
            {rows.map((e) => {
              const k = KINDS[e.kind] ?? { label: e.kind, tone: "text-muted" };
              return (
                <li key={e.id} className="px-4 py-3 text-sm">
                  <div className="flex flex-wrap items-center gap-x-2 text-xs">
                    <span className={`font-medium ${k.tone}`}>{k.label}</span>
                    {e.account && <span className="text-faint">· {e.account}</span>}
                    <span className="text-faint">· {new Date(e.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "medium" })}</span>
                  </div>
                  <p className="mt-1 text-muted">{e.message}</p>
                </li>
              );
            })}
          </ol>
        )}
      {more && rows && <button onClick={() => load(rows[rows.length - 1].id)} className="w-full rounded-xl border border-line py-2 text-sm hover:border-accent">Show older</button>}
    </div>
  );
}
