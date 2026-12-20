"use client";
import { useEffect, useRef } from "react";
import { api, ApiError } from "@/lib/api";

export type SourceKind = "youtube" | "pdf" | "text" | "csv" | "note";
export type SourceStatus = "queued" | "reading" | "analysing" | "indexing" | "ready" | "needs_transcript" | "failed";

export type Source = {
  id: string; kind: SourceKind; title: string; url: string | null; author: string | null; filename: string | null;
  size_bytes: number | null; status: SourceStatus; step: string | null; progress: number; error: string | null;
  created_at: string; has_notes: boolean; strategies: number; chunks: number; original_kept: boolean;
  wait_seconds?: number; busy?: boolean;
};

export type Gate = { key: string; label: string; phase: number; status: "passed" | "not_passed" | "not_available" | "not_tested"; note: string };

export type Strategy = {
  id: string; source_id: string; source_title: string; name: string; fields: Record<string, string | null>;
  where: string | null; claimed_results: string | null; edited_fields: string[]; completeness_pct: number; missing: string[];
  gates: Gate[]; status: string; can_trade: false; status_note: string; updated_at: string;
};

type Item = { text?: string; indicator?: string; settings?: string; claim?: string; why?: string; where?: string | null };
export type Notes = {
  summary: string; key_ideas: Item[]; trading_rules: Item[]; indicator_settings: Item[]; entry_exit_logic: Item[];
  risk_principles: Item[]; unsupported_claims: Item[]; markets_mentioned: string[];
  data_profile?: { rows: number; columns: { name: string; type: string }[] };
};

export type SourceDetail = Source & {
  notes: Notes | null; notes_by: string | null; notes_error: string | null; embed_error: string | null; partial_reason: string | null;
  original_note: string | null; pages: number | null; text_source: string | null; text: string; text_truncated: boolean;
  text_chars: number; strategy_specs: Strategy[];
};

export type SearchHit = {
  source_id: string; source_title: string; source_kind: SourceKind; author: string | null; location: string | null;
  page: number | null; seconds: number | null; link: string | null; excerpt: string; matched_by: string[];
};

export type AcademyStatus = {
  ai_connected: boolean; file_store_connected: boolean; max_file_mb: number; direct_upload_mb: number; sources: number; file_bytes_used: number;
};

export const SPEC_LABELS: [string, string][] = [
  ["market", "Market(s)"], ["timeframe", "Timeframe"], ["indicators", "Indicators and settings"], ["entry_rules", "Entry rules"],
  ["exit_rules", "Exit rules (take profit)"], ["stop_loss", "Stop-loss logic"], ["position_sizing", "Position sizing"],
  ["risk_reward", "Reward-to-risk assumption"], ["market_conditions", "Market conditions it needs"], ["limitations", "Limitations and warnings"],
];

export const ACTIVE: SourceStatus[] = ["queued", "reading", "analysing", "indexing"];

export function fmtBytes(n: number | null | undefined) {
  if (!n) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export function statusLabel(s: SourceStatus) {
  return ({ queued: "Waiting", reading: "Reading", analysing: "Writing notes", indexing: "Making searchable", ready: "Ready",
            needs_transcript: "Needs transcript", failed: "Didn't work" } as const)[s];
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/**
 * Keeps working on unfinished sources while the page is open: each call does one small step.
 * If the page closes, work pauses and carries on next time the Academy is opened.
 */
export function useProcessor(sources: Source[], onUpdate: (s: Source) => void) {
  const running = useRef(new Set<string>());
  const alive = useRef(true);
  const update = useRef(onUpdate);
  update.current = onUpdate;
  useEffect(() => () => { alive.current = false; }, []);

  useEffect(() => {
    alive.current = true;
    for (const s of sources) {
      if (!ACTIVE.includes(s.status) || running.current.has(s.id)) continue;
      running.current.add(s.id);
      (async () => {
        let failures = 0;
        try {
          while (alive.current) {
            let r: Source;
            try {
              r = await api<Source>(`/academy/sources/${s.id}/process`, { method: "POST" });
              failures = 0;
            } catch (e) {
              if ((e as ApiError).status === 404) break;
              failures += 1;
              if (failures >= 4) break;
              await sleep(5000);
              continue;
            }
            update.current(r);
            if (!ACTIVE.includes(r.status)) break;
            if (r.wait_seconds) await sleep(r.wait_seconds * 1000);
          }
        } finally {
          running.current.delete(s.id);
        }
      })();
    }
  }, [sources]);
}

export async function uploadFile(file: File, userId: string, directMb: number, storeConnected: boolean, onProgress: (p: number) => void): Promise<Source> {
  if (file.size <= directMb * 1024 * 1024) {
    let res: Response;
    try {
      res = await fetch(`/api/academy/upload?filename=${encodeURIComponent(file.name)}`, {
        method: "POST", body: file, credentials: "same-origin",
        headers: { "content-type": file.type || "application/octet-stream", "x-mm-client": "web" },
      });
    } catch {
      throw new ApiError(0, "Can't reach the server. Check your internet connection and try again.");
    }
    const data = await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(res.status, data?.detail ?? "The upload didn't work. Please try again.");
    onProgress(100);
    return data as Source;
  }
  if (!storeConnected) throw new ApiError(503, `Files over ${directMb} MB need the private file store, which isn't connected yet.`);
  const { upload } = await import("@vercel/blob/client");
  const safe = file.name.replace(/[^A-Za-z0-9._-]+/g, "_").slice(0, 120) || "file";
  const blob = await upload(`academy/${userId}/${safe}`, file, {
    access: "private", handleUploadUrl: "/api/academy/client-token", headers: { "x-mm-client": "web" },
    multipart: file.size > 8 * 1024 * 1024, onUploadProgress: (p) => onProgress(Math.round(p.percentage)),
  });
  return api<Source>("/academy/sources/file", { method: "POST", body: { blob_url: blob.url, filename: file.name } });
}

export function youtubeAt(url: string | null, seconds: number | null) {
  if (!url) return null;
  return seconds == null ? url : `${url}&t=${seconds}s`;
}
