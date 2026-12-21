"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Lock, LogOut, Menu, X } from "lucide-react";
import { Bell } from "@/components/Bell";
import { Logo, LogoMark } from "@/components/Logo";
import { api, ApiError, type User } from "@/lib/api";
import { CURRENT_PHASE, NAV } from "@/lib/nav";
import { UserCtx } from "@/lib/user";


const MODE_SHORT: Record<string, string> = { research: "Research mode", paper: "Paper trading", approval: "Approval mode", autonomous: "Autonomous" };

function isActive(path: string, href: string) {
  return href === "/app" ? path === "/app" : path.startsWith(href);
}

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState("");
  const [moreOpen, setMoreOpen] = useState(false);
  const [mode, setMode] = useState<{ mode: string; stop: boolean } | null>(null);

  useEffect(() => {
    api<User>("/auth/me")
      .then(setUser)
      .catch((e: ApiError) => (e.status === 401 ? router.replace("/login") : setError(e.message)));
  }, [router]);

  useEffect(() => setMoreOpen(false), [path]);
  useEffect(() => {
    if (!user) return;
    const load = () => api<{ operating_mode: string; emergency_stop: boolean }>("/settings")
      .then((s) => setMode({ mode: s.operating_mode, stop: s.emergency_stop })).catch(() => setMode(null));
    load();
    // Settings and the Trading page tell the badge when the mode or the emergency stop changes.
    window.addEventListener("mm:mode-changed", load);
    return () => window.removeEventListener("mm:mode-changed", load);
  }, [user, path]);

  async function logout() {
    try { await api("/auth/logout", { method: "POST" }); } finally { router.replace("/login"); }
  }

  if (!user) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-4 px-6 text-center">
        <LogoMark size={40} />
        {error ? (
          <>
            <p className="max-w-sm text-sm text-muted">{error}</p>
            <button onClick={() => location.reload()} className="rounded-lg border border-line px-4 py-2 text-sm">Try again</button>
          </>
        ) : <p className="text-sm text-muted">Loading your workspace…</p>}
      </div>
    );
  }

  const nav = NAV.filter((n) => !n.ownerOnly || user.is_owner);
  const mobileMain = nav.filter((n) => ["overview", "analyst", "signals"].includes(n.key));

  return (
    <UserCtx.Provider value={{ user, setUser }}>
      <div className="min-h-dvh lg:grid lg:grid-cols-[248px_1fr]">
        {/* Desktop sidebar */}
        <aside className="sticky top-0 hidden h-dvh flex-col border-r border-line-soft bg-panel/60 lg:flex">
          <div className="flex items-center justify-between px-5 py-4"><Link href="/app"><Logo /></Link><Bell align="left" /></div>
          <nav className="flex-1 space-y-0.5 overflow-y-auto px-3">
            {nav.map((n) => {
              const active = isActive(path, n.href);
              const locked = n.phase > CURRENT_PHASE;
              return (
                <Link key={n.key} href={n.href}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition ${active ? "bg-accent-soft text-text" : "text-muted hover:bg-panel-2 hover:text-text"}`}>
                  <n.icon className={`h-4 w-4 ${active ? "text-accent" : ""}`} />
                  <span className="flex-1">{n.label}</span>
                  {locked && <span className="num text-[10px] text-faint">P{n.phase}</span>}
                </Link>
              );
            })}
          </nav>
          {mode && (
            <Link href={mode.stop ? "/app/trading" : "/app/settings"} className={`mx-3 mb-2 rounded-lg border px-3 py-2 text-xs ${mode.stop ? "border-down/40 bg-down/10 text-down" : "border-line-soft text-muted hover:text-text"}`}>
              {mode.stop ? "Emergency stop is ON" : `Mode: ${MODE_SHORT[mode.mode] ?? mode.mode}`}
            </Link>
          )}
          <div className="border-t border-line-soft p-3">
            <div className="flex items-center gap-3 rounded-lg px-2 py-2">
              <div className="flex h-8 w-8 items-center justify-center rounded-full bg-accent-soft text-sm font-medium text-accent">{user.full_name[0]?.toUpperCase()}</div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm">{user.full_name}</p>
                <p className="truncate text-xs text-faint">{user.email}</p>
              </div>
              <button onClick={logout} title="Log out" aria-label="Log out" className="rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-text"><LogOut className="h-4 w-4" /></button>
            </div>
          </div>
        </aside>

        {/* Mobile top bar */}
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-line-soft bg-ink/90 px-4 backdrop-blur lg:hidden">
          <Link href="/app"><Logo size={24} /></Link>
          <div className="flex items-center gap-1">{mode && (mode.stop
            ? <Link href="/app/trading" className="rounded-full border border-down/40 bg-down/15 px-2.5 py-1 text-[11px] font-medium text-down">Emergency stop</Link>
            : <Link href="/app/settings" className="rounded-full border border-up/30 bg-up/10 px-2.5 py-1 text-[11px] text-up">{MODE_SHORT[mode.mode] ?? mode.mode}</Link>)}<Bell /></div>
        </header>

        <main className="min-w-0 pb-24 lg:pb-0">{children}</main>

        {/* Mobile bottom nav */}
        <nav className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-line-soft bg-ink/95 pb-[env(safe-area-inset-bottom)] backdrop-blur lg:hidden">
          {mobileMain.map((n) => (
            <Link key={n.key} href={n.href} className={`flex flex-col items-center gap-1 py-2.5 text-[11px] ${isActive(path, n.href) ? "text-accent" : "text-muted"}`}>
              <n.icon className="h-5 w-5" />{n.label === "Weekly Outlook" ? "Outlook" : n.label}
            </Link>
          ))}
          <button onClick={() => setMoreOpen(true)} className={`flex flex-col items-center gap-1 py-2.5 text-[11px] ${moreOpen ? "text-accent" : "text-muted"}`}>
            <Menu className="h-5 w-5" />More
          </button>
        </nav>

        {/* Mobile "More" sheet */}
        {moreOpen && (
          <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true">
            <div className="absolute inset-0 bg-black/60" onClick={() => setMoreOpen(false)} />
            <div className="absolute inset-x-0 bottom-0 max-h-[80dvh] overflow-y-auto rounded-t-2xl border-t border-line bg-panel p-4 pb-[calc(1rem+env(safe-area-inset-bottom))]">
              <div className="mb-3 flex items-center justify-between">
                <p className="font-medium">All sections</p>
                <button onClick={() => setMoreOpen(false)} aria-label="Close" className="rounded-md p-1.5 text-muted"><X className="h-5 w-5" /></button>
              </div>
              <div className="grid grid-cols-3 gap-2">
                {nav.map((n) => (
                  <Link key={n.key} href={n.href}
                    className={`relative flex flex-col items-center gap-2 rounded-xl border p-3 text-center text-xs ${isActive(path, n.href) ? "border-accent/50 bg-accent-soft" : "border-line bg-panel-2"}`}>
                    <n.icon className="h-5 w-5 text-accent" />{n.label}
                    {n.phase > CURRENT_PHASE && <Lock className="absolute right-2 top-2 h-3 w-3 text-faint" />}
                  </Link>
                ))}
              </div>
              <button onClick={logout} className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl border border-line py-3 text-sm text-muted">
                <LogOut className="h-4 w-4" /> Log out
              </button>
            </div>
          </div>
        )}
      </div>
    </UserCtx.Provider>
  );
}
