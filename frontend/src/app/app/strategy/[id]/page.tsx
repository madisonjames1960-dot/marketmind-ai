"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, Bot, CheckCircle2, ChevronDown, CircleAlert, Lock, Pencil, RotateCcw, ShieldAlert, Sparkles } from "lucide-react";
import { GateIcon, RulesView } from "@/components/lab/parts";
import { RulesEditor } from "@/components/lab/RulesEditor";
import { RunRow } from "@/components/lab/RunRow";
import { TestSetup } from "@/components/lab/TestSetup";
import { api } from "@/lib/api";
import { shortDate, type LabStatus, type RulesVersion, type StrategyDetail } from "@/lib/lab";

function Section({ title, children, aside }: { title: string; children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2"><h2 className="text-base font-semibold">{title}</h2>{aside}</div>
      <div className="mt-4">{children}</div>
    </section>
  );
}

function FormView({ d }: { d: StrategyDetail }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="rounded-2xl border border-line bg-panel">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center justify-between gap-3 p-4 pb-1 text-left sm:p-5 sm:pb-1">
        <span className="block text-base font-semibold">The written strategy</span>
        <ChevronDown className={`h-4 w-4 shrink-0 text-faint transition ${open ? "rotate-180" : ""}`} />
      </button>
      <p className="px-4 pb-4 text-xs text-faint sm:px-5 sm:pb-5">From <Link href={`/app/academy/${d.source_id}`} className="underline-offset-2 hover:underline">{d.source_title}</Link>{d.where ? ` · at ${d.where}` : ""}</p>
      {open && (
        <div className="border-t border-line-soft p-4 sm:p-5">
          <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            {Object.entries(d.labels).map(([k, label]) => (
              <div key={k}><dt className="text-[11px] uppercase tracking-wide text-faint">{label}</dt>
                {d.fields[k] ? <dd className="mt-0.5 text-sm leading-relaxed">{d.fields[k]}</dd> : <dd className="mt-0.5 text-sm text-warn">Missing</dd>}</div>
            ))}
          </dl>
          {d.claimed_results && (
            <p className="mt-4 flex gap-2 rounded-xl border border-down/30 bg-down/10 p-3 text-xs text-muted"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-down" />
              <span><span className="font-medium text-text">Claimed results, not checked: </span>{d.claimed_results}</span></p>
          )}
          <Link href={`/app/academy/${d.source_id}#strategy-${d.id}`} className="mt-4 inline-flex items-center gap-1.5 text-sm text-accent hover:underline"><Pencil className="h-3.5 w-3.5" />Fill in or correct it in the Academy</Link>
        </div>
      )}
    </section>
  );
}

function RulesSection({ d, ai, onChange }: { d: StrategyDetail; ai: boolean; onChange: (r: RulesVersion) => void }) {
  const [busy, setBusy] = useState<"" | "translate" | "confirm">("");
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const [askAgain, setAskAgain] = useState(false);
  const [editing, setEditing] = useState(false);
  const r = d.rules;

  async function translate() {
    setBusy("translate"); setErr("");
    try { onChange(await api<RulesVersion>(`/lab/strategies/${d.id}/translate`, { method: "POST", body: { note: note.trim() || null } })); setNote(""); setAskAgain(false); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  }
  async function confirm() {
    if (!r) return;
    setBusy("confirm"); setErr("");
    try { onChange(await api<RulesVersion>(`/lab/strategies/${d.id}/rules/${r.version}/confirm`, { method: "POST" })); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(""); }
  }

  if (!d.rules_complete) {
    return <Section title="Test rules"><p className="text-sm text-muted">This strategy is missing core rules. <Link href={`/app/academy/${d.source_id}#strategy-${d.id}`} className="text-accent hover:underline">Fill them in</Link> first.</p></Section>;
  }
  const status = !r ? null : r.rules === null ? "none" : r.form_changed_since ? "changed" : r.confirmed ? "confirmed" : "check";
  return (
    <Section title="Test rules" aside={r && <span className="text-xs text-faint">Version {r.version} · by {r.made_by === "ai" ? "the AI" : "you"} · {shortDate(r.created_at, true)}</span>}>
      {!r && (
        <div>
          <p className="text-sm leading-relaxed text-muted">The AI reads the written strategy and suggests how it fits the Lab&apos;s building blocks (moving averages, RSI, MACD, Bollinger Bands, ATR, breakouts, stop-loss and take-profit types). You check the result before any test.</p>
          {!ai && <p className="mt-2 text-sm text-warn">The AI isn&apos;t connected, so this can&apos;t be done yet.</p>}
          <button onClick={translate} disabled={!ai || busy !== ""} className="mt-4 inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
            <Sparkles className="h-4 w-4" />{busy === "translate" ? "Reading the strategy… (up to a minute)" : "Turn the rules into a test"}</button>
        </div>
      )}
      {r && editing && r.rules && <RulesEditor specId={d.id} version={r} onSaved={(v) => { onChange(v); setEditing(false); }} onCancel={() => setEditing(false)} />}
      {r && !editing && (
        <div className="space-y-4">
          {status === "confirmed" && <p className="flex items-center gap-2 text-sm text-up"><CheckCircle2 className="h-4 w-4" />Confirmed. Ready to test.</p>}
          {status === "check" && <p className="flex items-start gap-2 rounded-xl border border-accent/30 bg-accent-soft p-3 text-sm"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-accent" />Check these rules against the written strategy, then confirm them. Nothing is tested until you do.</p>}
          {status === "changed" && <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/10 p-3 text-sm text-warn"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />The written strategy changed after these rules were made. Check them again, or ask the AI again.</p>}
          {status === "none" && <p className="flex items-start gap-2 rounded-xl border border-warn/30 bg-warn/10 p-3 text-sm text-warn"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />The core rules couldn&apos;t be turned into building blocks, so this can&apos;t be tested as it is.</p>}
          {r.plain && <RulesView plain={r.plain} />}
          {r.untestable.length > 0 && (
            <div className="rounded-xl border border-warn/30 bg-warn/5 p-3">
              <p className="text-xs font-medium text-warn">The Lab can&apos;t test these parts{r.rules ? ", so tests run without them" : ""}</p>
              <ul className="mt-1.5 space-y-1 text-xs text-muted">{r.untestable.map((u, i) => <li key={i}>• {u.text ? <span className="text-text">{u.text.replace(/[.\s]+$/, "")}</span> : null}{u.text && u.why ? ` (${u.why.replace(/[.\s]+$/, "")})` : u.why}</li>)}</ul>
            </div>
          )}
          {r.assumptions.length > 0 && (
            <div className="rounded-xl border border-line-soft bg-panel-2/50 p-3">
              <p className="text-xs font-medium">Assumed (not in the written strategy)</p>
              <ul className="mt-1.5 space-y-1 text-xs text-muted">{r.assumptions.map((a, i) => <li key={i}>• {a}</li>)}</ul>
            </div>
          )}
          {r.tunable.length > 0 && <p className="text-xs text-faint">The walk-forward test may adjust {r.tunable.join(" and ")} by up to 25% either way.</p>}
          {err && <p role="alert" className="text-sm text-down">{err}</p>}
          <div className="flex flex-wrap gap-2">
            {r.rules && (status === "check" || status === "changed") && (
              <button onClick={confirm} disabled={busy !== ""} className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-60">
                <CheckCircle2 className="h-4 w-4" />{busy === "confirm" ? "Saving…" : "These rules match"}</button>
            )}
            {r.rules && <button onClick={() => setEditing(true)} className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><Pencil className="h-4 w-4" />Change numbers</button>}
            <button onClick={() => setAskAgain(!askAgain)} disabled={!ai} className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint disabled:opacity-50"><RotateCcw className="h-4 w-4" />Ask the AI again</button>
          </div>
          {askAgain && (
            <div className="space-y-2">
              <label htmlFor="note" className="text-sm font-medium">What should change? (optional)</label>
              <textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} placeholder="e.g. The stop goes below the last 5 candles, not 10. Only buy, never sell."
                className="w-full resize-y rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" />
              <button onClick={translate} disabled={busy !== ""} className="rounded-xl bg-accent px-4 py-2 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-60">{busy === "translate" ? "Working… (up to a minute)" : "Make new rules"}</button>
            </div>
          )}
        </div>
      )}
    </Section>
  );
}

export default function StrategyPage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<StrategyDetail | null>(null);
  const [status, setStatus] = useState<LabStatus | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<StrategyDetail>(`/lab/strategies/${id}`).then(setD).catch((e) => setErr(e.message)); }, [id]);
  useEffect(() => { load(); api<LabStatus>("/lab/status").then(setStatus).catch(() => {}); }, [load]);

  if (err) return <div className="mx-auto max-w-3xl px-4 py-10"><p className="text-sm text-down">{err}</p><Link href="/app/strategy" className="mt-3 inline-block text-sm text-accent">Back to the Strategy Lab</Link></div>;
  if (!d) return <div className="mx-auto max-w-3xl px-4 py-10 text-sm text-muted">Loading…</div>;
  const canTest = d.rules?.rules && d.rules.confirmed && !d.rules.form_changed_since;
  const phase5 = d.gates.filter((g) => g.phase === 5 || g.key === "rules_complete");
  return (
    <div className="mx-auto max-w-3xl space-y-5 px-4 py-6 sm:px-6 lg:py-10">
      <Link href="/app/strategy" className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-text"><ArrowLeft className="h-4 w-4" />Strategy Lab</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h1 className="text-2xl font-semibold tracking-tight">{d.name}</h1>
          <p className="mt-1 text-sm text-muted">{d.runs.length} {d.runs.length === 1 ? "test" : "tests"} so far{d.runs.length >= 5 ? ". Many tests of one strategy can mean it is being fitted to the past." : "."}</p></div>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/30 bg-warn/10 px-2.5 py-1 text-[11px] text-warn"><Lock className="h-3 w-3" />Research only · can&apos;t trade</span>
      </div>

      <section className="rounded-2xl border border-line-soft bg-panel-2/50 p-4" aria-label="Checks">
        <p className="text-xs font-medium">Checks before it could ever trade</p>
        <ul className="mt-2 space-y-2">
          {d.gates.map((g) => (
            <li key={g.key} className="flex items-start gap-2 text-xs">
              <span className="mt-0.5 shrink-0"><GateIcon status={g.status === "not_available" || g.status === "not_tested" ? undefined : g.status} /></span>
              <span><span className={g.status === "passed" ? "text-text" : "text-muted"}>{g.label}</span><span className="block text-faint">{g.note}</span></span>
            </li>
          ))}
        </ul>
        {phase5.every((g) => g.status === "passed") && <p className="mt-2 text-xs text-up">All lab checks passed. You can switch it on in Trading to suggest paper trades.</p>}
      </section>

      <FormView d={d} />
      <RulesSection d={d} ai={status?.ai_connected ?? false} onChange={(r) => setD({ ...d, rules: r })} />

      <Section title="Run a test">
        {!canTest ? <p className="text-sm text-muted">Confirm the test rules above first.</p> :
          status ? <TestSetup specId={d.id} status={status} rules={d.rules!} /> : <p className="text-sm text-muted">Loading…</p>}
      </Section>

      {d.runs.length > 0 && (
        <section>
          <h2 className="text-base font-semibold">Past tests</h2>
          <ul className="mt-3 space-y-3">{d.runs.map((r) => <RunRow key={r.id} r={r} />)}</ul>
        </section>
      )}
      <Link href={`/app/analyst?q=${encodeURIComponent(`Explain my Strategy Lab results for "${d.name}" in simple words. What do they tell me, and what should I be careful about?`)}`}
        className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2 text-sm hover:border-faint"><Bot className="h-4 w-4" />Ask the AI about the results</Link>
    </div>
  );
}
