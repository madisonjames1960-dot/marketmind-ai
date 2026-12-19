"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Bell as BellIcon } from "lucide-react";
import { api } from "@/lib/api";

type Item = { id: string; kind: string; title: string; body: string; link: string | null; created_at: string; read: boolean };

export function Bell({ align = "right" }: { align?: "left" | "right" }) {
  const [data, setData] = useState<{ unread: number; items: Item[] }>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const load = useCallback(() => api<{ unread: number; items: Item[] }>("/notifications").then(setData).catch(() => {}), []);
  useEffect(() => { load(); const t = setInterval(load, 120_000); return () => clearInterval(t); }, [load]);

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && data.unread) {
      await api("/notifications/read-all", { method: "POST" }).catch(() => {});
      setData((d) => ({ unread: 0, items: d.items }));
    }
  }
  return (
    <div className="relative">
      <button onClick={toggle} aria-label={`Alerts${data.unread ? `, ${data.unread} new` : ""}`} className="relative rounded-lg p-2 text-muted hover:bg-panel-2 hover:text-text">
        <BellIcon className="h-5 w-5" />
        {data.unread > 0 && <span className="num absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 text-[10px] text-white">{data.unread}</span>}
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className={`absolute z-50 mt-2 w-80 max-w-[calc(100vw-2rem)] overflow-hidden rounded-xl border border-line bg-panel shadow-2xl ${align === "left" ? "left-0" : "right-0"}`}>
            <p className="border-b border-line-soft px-4 py-2.5 text-sm font-medium">Alerts</p>
            <ul className="max-h-96 divide-y divide-line-soft overflow-y-auto">
              {data.items.length === 0 && <li className="px-4 py-6 text-center text-sm text-muted">No alerts yet.</li>}
              {data.items.map((n) => (
                <li key={n.id}>
                  <Link href={n.link ?? "/app"} onClick={() => setOpen(false)} className="block px-4 py-3 hover:bg-panel-2">
                    <p className="text-sm">{n.title}</p>
                    {n.body && <p className="mt-0.5 line-clamp-2 text-xs text-muted">{n.body}</p>}
                    <p className="mt-1 text-[11px] text-faint">{new Date(n.created_at).toLocaleString()}</p>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
