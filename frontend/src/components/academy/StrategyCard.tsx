"use client";
import Link from "next/link";
import { useState } from "react";
import { CheckCircle2, CircleDashed, Lock, Pencil, ShieldAlert, XCircle } from "lucide-react";
import { api } from "@/lib/api";
import { SPEC_LABELS, type Strategy } from "@/lib/academy";

function Gate({ g }: { g: Strategy["gates"][number] }) {
  const icon = g.status === "passed" ? <CheckCircle2 className="h-4 w-4 text-up" /> :
    g.status === "not_passed" ? <XCircle className="h-4 w-4 text-warn" /> : <CircleDashed className="h-4 w-4 text-faint" />;
  return (
    <li className="flex items-start gap-2 text-xs">
      <span className="mt-0.5 shrink-0">{icon}</span>
      <span><span className={g.status === "passed" ? "text-text" : "text-muted"}>{g.label}</span>
        <span className="block text-faint">{g.note}</span></span>
    </li>
  );
}

export function StrategyCard({ spec, showSource = false, onChange }: { spec: Strategy; showSource?: boolean; onChange?: (s: Strategy) => void }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [name, setName] = useState(spec.name);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  function start() {
    setDraft(Object.fromEntries(SPEC_LABELS.map(([k]) => [k, spec.fields[k] ?? ""])));
    setName(spec.name);
    setErr("");
    setEditing(true);
  }

  async function save() {
    setSaving(true);
    setErr("");
    try {
      const changed = Object.fromEntries(Object.entries(draft).filter(([k, v]) => (spec.fields[k] ?? "") !== v.trim()).map(([k, v]) => [k, v.trim() || null]));
      const out = await api<Strategy>(`/academy/strategies/${spec.id}`, { method: "PATCH", body: { name: name.trim() !== spec.name ? name.trim() : null, fields: changed } });
      onChange?.(out);
      setEditing(false);
    } catch (e) { setErr((e as Error).message); } finally { setSaving(false); }
  }

  const pct = spec.completeness_pct;
  return (
    <article id={`strategy-${spec.id}`} className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          {editing ? (
            <input value={name} onChange={(e) => setName(e.target.value)} aria-label="Strategy name" maxLength={200}
              className="w-full rounded-lg border border-line bg-panel-2 px-3 py-1.5 text-base font-semibold outline-none focus:border-accent" />
          ) : <h3 className="text-base font-semibold">{spec.name}</h3>}
          <p className="mt-1 text-xs text-faint">
            {showSource ? <>From <Link href={`/app/academy/${spec.source_id}#strategy-${spec.id}`} className="text-muted underline-offset-2 hover:underline">{spec.source_title}</Link></> : "From this source"}
            {spec.where ? ` · at ${spec.where}` : ""}
          </p>
        </div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/30 bg-warn/10 px-2.5 py-1 text-[11px] text-warn">
          <Lock className="h-3 w-3" /> Research only · can&apos;t trade
        </span>
      </div>

      <div className="mt-4">
        <div className="flex items-center justify-between text-xs"><span className="text-muted">Rules written down</span><span className="num">{pct}%</span></div>
        <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-panel-2"><div className={`h-full rounded-full ${pct >= 100 ? "bg-up" : "bg-accent"}`} style={{ width: `${pct}%` }} /></div>
      </div>

      <dl className="mt-4 grid gap-x-6 gap-y-3 sm:grid-cols-2">
        {SPEC_LABELS.map(([k, label]) => (
          <div key={k} className="min-w-0">
            <dt className="text-[11px] uppercase tracking-wide text-faint">{label}{spec.edited_fields.includes(k) && <span className="ml-1.5 normal-case tracking-normal text-accent">· you</span>}</dt>
            {editing ? (
              <textarea value={draft[k] ?? ""} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} rows={2} maxLength={1500} aria-label={label}
                placeholder="Missing — leave empty if you don't know"
                className="mt-1 w-full resize-y rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-sm outline-none focus:border-accent" />
            ) : spec.fields[k] ? <dd className="mt-0.5 text-sm leading-relaxed">{spec.fields[k]}</dd>
              : <dd className="mt-0.5 text-sm text-warn">Missing</dd>}
          </div>
        ))}
      </dl>

      {spec.claimed_results && (
        <p className="mt-4 flex gap-2 rounded-xl border border-down/30 bg-down/10 p-3 text-xs text-muted">
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-down" />
          <span><span className="font-medium text-text">Claimed results, not checked: </span>{spec.claimed_results}</span>
        </p>
      )}

      <div className="mt-4 rounded-xl border border-line-soft bg-panel-2/60 p-3">
        <p className="text-xs font-medium">Checks before it could ever trade</p>
        <ul className="mt-2 space-y-2">{spec.gates.map((g) => <Gate key={g.key} g={g} />)}</ul>
      </div>

      {err && <p className="mt-3 text-sm text-down">{err}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        {editing ? (
          <>
            <button onClick={save} disabled={saving} className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-60">{saving ? "Saving…" : "Save"}</button>
            <button onClick={() => setEditing(false)} className="rounded-xl border border-line px-4 py-2 text-sm hover:border-faint">Cancel</button>
          </>
        ) : (
          <button onClick={start} className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><Pencil className="h-4 w-4" />Fill in or correct</button>
        )}
        {spec.gates[0]?.status === "passed" && (
          <Link href={`/app/strategy/${spec.id}`} className="rounded-xl border border-accent/40 px-4 py-2 text-sm text-accent hover:border-accent">Test in the Strategy Lab</Link>
        )}
        <Link href={`/app/analyst?q=${encodeURIComponent(`Explain the "${spec.name}" strategy from my Academy in simple words, and tell me what's missing before it could be tested.`)}`}
          className="rounded-xl border border-line px-4 py-2 text-sm hover:border-faint">Ask the AI about it</Link>
      </div>
    </article>
  );
}
