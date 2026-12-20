"use client";
import { useCallback, useEffect, useState } from "react";
import { Loader2, NotebookPen } from "lucide-react";
import { api } from "@/lib/api";
import { type JournalEntry, type Money } from "@/lib/trading";
import { MoneyBadge } from "@/components/trading/parts";

const FILTERS: { key: "" | Money; label: string }[] = [
  { key: "", label: "All" }, { key: "paper", label: "Paper" }, { key: "demo", label: "Demo" }, { key: "real", label: "Real money" },
];

const TONE: Record<string, string> = {
  blocked: "text-down", order_failed: "text-down", stop_missing: "text-down", emergency_on: "text-down", live_unlocked: "text-down",
  opened: "text-up", stop_confirmed: "text-up", approved: "text-up", closed: "text-text", waiting: "text-warn", watcher: "text-warn",
};

function when(iso: string) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export default function JournalPage() {
  const [rows, setRows] = useState<JournalEntry[] | null>(null);
  const [more, setMore] = useState(false);
  const [money, setMoney] = useState<"" | Money>("");
  const [err, setErr] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);

  const load = useCallback((before?: number) => {
    const q = new URLSearchParams({ limit: "100" });
    if (money) q.set("money", money);
    if (before) q.set("before", String(before));
    return api<{ entries: JournalEntry[]; more: boolean }>(`/trading/journal?${q}`).then((r) => {
      setRows((old) => (before && old ? [...old, ...r.entries] : r.entries)); setMore(r.more);
    }).catch((e) => setErr(e.message));
  }, [money]);
  useEffect(() => { setRows(null); load(); }, [load]);

  return (
    <div className="mx-auto max-w-3xl space-y-4 px-4 py-6 sm:px-6 lg:py-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Journal</h1>
        <p className="mt-1 text-sm text-muted">Every trade idea, safety check, approval, order and close, with the reason. Entries can&apos;t be edited or deleted.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {FILTERS.map((f) => (
          <button key={f.key} onClick={() => setMoney(f.key)}
            className={`rounded-full border px-3 py-1.5 text-sm ${money === f.key ? "border-accent bg-accent-soft text-text" : "border-line text-muted hover:border-faint"}`}>{f.label}</button>
        ))}
      </div>
      {err && <p className="text-sm text-down">{err}</p>}
      {rows === null ? <p className="flex items-center gap-2 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>
        : rows.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-line p-8 text-center">
            <NotebookPen className="mx-auto h-8 w-8 text-accent" />
            <p className="mt-3 font-medium">Nothing here yet</p>
            <p className="mt-1 text-sm text-muted">The journal fills in as soon as you or MarketMind suggests a trade.</p>
          </div>
        ) : (
          <ol className="space-y-2">
            {rows.map((r) => (
              <li key={r.id} className="rounded-xl border border-line bg-panel p-3.5">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className={`font-medium ${TONE[r.kind] ?? "text-muted"}`}>{r.kind_label}</span>
                  <MoneyBadge m={r.money} />
                  {r.account && <span className="text-faint">{r.account}</span>}
                  <span className="num ml-auto text-faint">{when(r.at)}</span>
                </div>
                <p className="mt-1.5 text-sm leading-relaxed">{r.summary}</p>
              </li>
            ))}
          </ol>
        )}
      {more && rows && (
        <button onClick={async () => { setLoadingMore(true); await load(rows[rows.length - 1].id); setLoadingMore(false); }} disabled={loadingMore}
          className="w-full rounded-xl border border-line py-2.5 text-sm text-muted hover:border-faint disabled:opacity-50">{loadingMore ? "Loading…" : "Show older entries"}</button>
      )}
    </div>
  );
}
