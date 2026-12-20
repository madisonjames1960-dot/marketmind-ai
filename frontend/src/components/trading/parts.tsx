"use client";
import { useState } from "react";
import { CheckCircle2, ChevronDown, XCircle } from "lucide-react";
import { type Check, type Money, MONEY_LABEL, moneyTone } from "@/lib/trading";

export function MoneyBadge({ m }: { m: Money | null | undefined }) {
  if (!m) return null;
  return <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium ${moneyTone(m)}`}>{MONEY_LABEL[m]}</span>;
}

export function Checks({ checks, open: startOpen = false }: { checks: Check[]; open?: boolean }) {
  const [open, setOpen] = useState(startOpen);
  const failed = checks.filter((c) => !c.ok);
  return (
    <div>
      <button type="button" onClick={() => setOpen(!open)} className="flex items-center gap-1.5 text-xs text-muted hover:text-text">
        {failed.length === 0
          ? <><CheckCircle2 className="h-3.5 w-3.5 text-up" />All {checks.length} safety checks passed</>
          : <><XCircle className="h-3.5 w-3.5 text-down" />{failed.length} of {checks.length} safety checks failed</>}
        <ChevronDown className={`h-3.5 w-3.5 transition ${open ? "rotate-180" : ""}`} />
      </button>
      {!open && failed.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-down">{failed.slice(0, 3).map((c) => <li key={c.key}>• {c.detail}</li>)}</ul>
      )}
      {open && (
        <ul className="mt-2 grid gap-1 text-xs sm:grid-cols-2">
          {checks.map((c) => (
            <li key={c.key} className="flex gap-1.5 rounded-lg bg-panel-2 px-2.5 py-1.5">
              {c.ok ? <CheckCircle2 className="mt-px h-3.5 w-3.5 shrink-0 text-up" /> : <XCircle className="mt-px h-3.5 w-3.5 shrink-0 text-down" />}
              <span><span className={c.ok ? "text-text" : "text-down"}>{c.label}.</span> <span className="text-muted">{c.detail}</span></span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Confirm({ title, children, confirmLabel, danger, busy, onConfirm, onCancel }: {
  title: string; children: React.ReactNode; confirmLabel: string; danger?: boolean; busy?: boolean;
  onConfirm: () => void; onCancel: () => void;
}) {
  return (
    <div className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center" role="dialog" aria-modal="true" aria-label={title}>
      <div className="absolute inset-0 bg-black/70" onClick={busy ? undefined : onCancel} />
      <div className="relative w-full max-w-md rounded-t-2xl border border-line bg-panel p-5 pb-[calc(1.25rem+env(safe-area-inset-bottom))] sm:rounded-2xl sm:pb-5">
        <h2 className="text-lg font-semibold">{title}</h2>
        <div className="mt-2 space-y-2 text-sm text-muted">{children}</div>
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button type="button" onClick={onCancel} disabled={busy} className="rounded-xl border border-line px-4 py-2.5 text-sm hover:border-faint disabled:opacity-50">Cancel</button>
          <button type="button" onClick={onConfirm} disabled={busy}
            className={`rounded-xl px-4 py-2.5 text-sm font-medium text-white disabled:opacity-50 ${danger ? "bg-down hover:bg-down/90" : "bg-accent hover:bg-accent-strong"}`}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

export const inputCls = "w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-[15px] outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";

export function plTone(v: number | null | undefined): string {
  return (v ?? 0) < 0 ? "text-down" : (v ?? 0) > 0 ? "text-up" : "";
}
