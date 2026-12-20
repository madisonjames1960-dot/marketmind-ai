"use client";
import Link from "next/link";
import { ChevronRight } from "lucide-react";
import { GateList, VerdictPill } from "@/components/lab/parts";
import { pct, shortDate, type RunSummary } from "@/lib/lab";

export function RunRow({ r }: { r: RunSummary }) {
  return (
    <li>
      <Link href={`/app/strategy/runs/${r.id}`} className="flex items-center gap-3 rounded-xl border border-line bg-panel p-3 hover:border-faint sm:p-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-medium">{r.strategy_name}</span>
            {r.status === "done" ? <VerdictPill v={r.verdict} small /> :
              r.status === "failed" ? <span className="rounded-full border border-down/30 bg-down/10 px-2 py-0.5 text-[11px] text-down">Didn&apos;t finish</span> :
              <span className="rounded-full border border-accent/30 bg-accent-soft px-2 py-0.5 text-[11px] text-accent">Running · {r.progress}%</span>}
          </div>
          <p className="mt-1 text-xs text-faint">{r.market} · {r.timeframe_label} · {shortDate(r.created_at, true)}
            {r.status === "done" && <> · <span className="num">{r.trades} trades</span> · <span className={`num ${(r.return_pct ?? 0) >= 0 ? "text-up" : "text-down"}`}>{pct(r.return_pct)}</span></>}
          </p>
          {r.status === "done" && <div className="mt-2"><GateList gates={r.gates} compact /></div>}
        </div>
        <ChevronRight className="h-4 w-4 shrink-0 text-faint" />
      </Link>
    </li>
  );
}

