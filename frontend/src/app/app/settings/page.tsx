"use client";
import { useEffect, useState } from "react";
import { CheckCircle2, Lock } from "lucide-react";
import { api, type Settings } from "@/lib/api";
import { useUser } from "@/lib/user";

const TIMEZONES = ["Africa/Lagos", "Africa/Johannesburg", "Africa/Nairobi", "Africa/Cairo", "Europe/London", "Europe/Berlin", "America/New_York",
  "America/Chicago", "America/Los_Angeles", "Asia/Dubai", "Asia/Singapore", "Asia/Tokyo", "Australia/Sydney", "UTC"];

function Section({ title, desc, children }: { title: string; desc?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-panel p-5 sm:p-6">
      <h2 className="font-medium">{title}</h2>
      {desc && <p className="mt-1 text-sm text-muted">{desc}</p>}
      <div className="mt-5">{children}</div>
    </section>
  );
}

const inputCls = "w-full rounded-xl border border-line bg-panel-2 px-3.5 py-2.5 text-[15px] outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";

function Choice({ value, current, onPick, label, sub }: { value: string; current: string; onPick: (v: string) => void; label: string; sub: string }) {
  const on = value === current;
  return (
    <button type="button" onClick={() => onPick(value)}
      className={`rounded-xl border p-3.5 text-left transition ${on ? "border-accent bg-accent-soft" : "border-line bg-panel-2 hover:border-faint"}`}>
      <p className="text-sm font-medium">{label}</p><p className="mt-0.5 text-xs text-muted">{sub}</p>
    </button>
  );
}

type Limits = Record<string, { label: string; limit: number | null; used: number }>;

function Allowance() {
  const [l, setL] = useState<Limits | null>(null);
  useEffect(() => { api<Limits>("/me/limits").then(setL).catch(() => setL(null)); }, []);
  if (!l) return null;
  return (
    <Section title="Today's allowance" desc="The owner sets these so the free AI and price data last for everyone. They start again at midnight (UTC).">
      <ul className="grid gap-2 sm:grid-cols-2">
        {Object.entries(l).map(([k, v]) => (
          <li key={k} className="flex items-center justify-between rounded-xl border border-line bg-panel-2 px-3.5 py-2.5 text-sm">
            <span className="text-muted">{v.label}</span><span className="num">{v.used} of {v.limit}</span>
          </li>
        ))}
      </ul>
    </Section>
  );
}

export default function SettingsPage() {
  const { user, setUser } = useUser();
  const [s, setS] = useState<Settings | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pw, setPw] = useState({ current: "", next: "" });
  const [pwMsg, setPwMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => { api<Settings>("/settings").then(setS).catch((e) => setMsg({ ok: false, text: e.message })); }, []);

  async function save(patch: Partial<Settings>) {
    setMsg(null);
    try {
      const next = await api<Settings>("/settings", { method: "PATCH", body: patch });
      setS(next);
      if (patch.full_name) setUser({ ...user, full_name: next.full_name });
      setMsg({ ok: true, text: "Saved." });
      if (patch.operating_mode) window.dispatchEvent(new Event("mm:mode-changed"));
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  async function changePassword(e: React.FormEvent) {
    e.preventDefault();
    setPwMsg(null);
    try {
      await api("/auth/change-password", { method: "POST", body: { current_password: pw.current, new_password: pw.next } });
      setPw({ current: "", next: "" });
      setPwMsg({ ok: true, text: "Password changed. Other devices have been logged out." });
    } catch (err) { setPwMsg({ ok: false, text: (err as Error).message }); }
  }

  if (!s) return <div className="p-8 text-sm text-muted">{msg?.text ?? "Loading settings…"}</div>;

  return (
    <div className="mx-auto max-w-3xl space-y-5 px-4 py-6 sm:px-6 lg:py-8">
      <div className="flex items-end justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        {msg && <p className={`flex items-center gap-1.5 text-sm ${msg.ok ? "text-up" : "text-down"}`}>{msg.ok && <CheckCircle2 className="h-4 w-4" />}{msg.text}</p>}
      </div>

      <Section title="Profile">
        <form className="grid gap-4 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save({ full_name: new FormData(e.currentTarget).get("name") as string }); }}>
          <label><span className="mb-1.5 block text-sm">Name</span><input name="name" defaultValue={s.full_name} minLength={2} className={inputCls} /></label>
          <label><span className="mb-1.5 block text-sm">Email</span><input value={s.email} disabled className={`${inputCls} opacity-60`} /></label>
          <button className="rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong sm:col-span-2 sm:justify-self-start">Save name</button>
        </form>
      </Section>

      <Section title="Region" desc="Used for weekly report timing and how times are shown.">
        <div className="grid gap-4 sm:grid-cols-2">
          <label><span className="mb-1.5 block text-sm">Timezone</span>
            <select value={s.timezone} onChange={(e) => save({ timezone: e.target.value })} className={inputCls}>
              {[...new Set([s.timezone, ...TIMEZONES])].map((t) => <option key={t}>{t}</option>)}
            </select>
          </label>
          <label><span className="mb-1.5 block text-sm">Main currency</span>
            <select value={s.base_currency} onChange={(e) => save({ base_currency: e.target.value })} className={inputCls}>
              {["USD", "NGN", "EUR", "GBP", "USDT"].map((c) => <option key={c}>{c}</option>)}
            </select>
          </label>
        </div>
      </Section>

      <Section title="How the AI talks to you">
        <p className="mb-2 text-sm text-muted">Answer style</p>
        <div className="grid gap-2 sm:grid-cols-2">
          <Choice value="simple" current={s.answer_style} onPick={(v) => save({ answer_style: v })} label="Simple" sub="Everyday words, short answers, terms explained." />
          <Choice value="detailed" current={s.answer_style} onPick={(v) => save({ answer_style: v })} label="Detailed" sub="Technical depth welcome." />
        </div>
        <p className="mb-2 mt-5 text-sm text-muted">Your trading experience</p>
        <div className="grid gap-2 sm:grid-cols-3">
          <Choice value="beginner" current={s.experience_level} onPick={(v) => save({ experience_level: v })} label="Beginner" sub="Explain the basics." />
          <Choice value="intermediate" current={s.experience_level} onPick={(v) => save({ experience_level: v })} label="Intermediate" sub="I know the basics." />
          <Choice value="advanced" current={s.experience_level} onPick={(v) => save({ experience_level: v })} label="Advanced" sub="Skip the basics." />
        </div>
      </Section>

      <Section title="Operating mode" desc="How trades may happen. Every trade still passes the safety checks, and real money always needs your tap.">
        <div className="grid gap-2 sm:grid-cols-2">
          {Object.entries(s.modes).map(([key, m]) => (
            <button key={key} type="button" disabled={!m.available} onClick={() => key !== s.operating_mode && save({ operating_mode: key })}
              className={`rounded-xl border p-3.5 text-left transition ${s.operating_mode === key ? "border-up/40 bg-up/5" : "border-line bg-panel-2 hover:border-faint"} ${!m.available ? "opacity-70" : ""}`}>
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium">{m.label}</p>
                {s.operating_mode === key ? <span className="text-[11px] text-up">Active</span>
                  : !m.available && <span className="flex items-center gap-1 text-[11px] text-faint"><Lock className="h-3 w-3" />Phase {m.unlocks_in_phase}</span>}
              </div>
              <p className="mt-1 text-xs text-muted">{m.description}</p>
            </button>
          ))}
        </div>
        {s.emergency_stop && <p className="mt-3 text-sm text-down">The emergency stop is on, so no new trades can start in any mode.</p>}
      </Section>

      <Section title="Risk limits" desc="Safe starting limits for a $100–$300 account. The risk engine checks them before every trade. Real-money caps are in the Risk Centre.">
        <dl className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {[["Risk per trade", `${s.risk_per_trade_pct}%`], ["Daily loss limit", `${s.daily_loss_limit_pct}%`], ["Weekly loss limit", `${s.weekly_loss_limit_pct}%`],
            ["Monthly review at", `${s.monthly_review_pct}% drawdown`], ["Max open positions", s.max_positions], ["Leverage", s.leverage_enabled ? "On" : "Off"]].map(([k, v]) => (
            <div key={String(k)} className="rounded-lg bg-panel-2 px-3 py-2.5"><dt className="text-xs text-faint">{k}</dt><dd className="num mt-0.5 text-sm">{v}</dd></div>
          ))}
        </dl>
      </Section>

      {!user.is_owner && <Allowance />}

      <Section title="Password" desc="Changing it logs out your other devices.">
        <form onSubmit={changePassword} className="grid gap-4 sm:grid-cols-2">
          <label><span className="mb-1.5 block text-sm">Current password</span><input type="password" required autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} className={inputCls} /></label>
          <label><span className="mb-1.5 block text-sm">New password</span><input type="password" required minLength={10} autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} className={inputCls} /></label>
          <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
            <button className="rounded-xl border border-line bg-panel-2 px-4 py-2.5 text-sm hover:border-faint">Change password</button>
            {pwMsg && <p className={`text-sm ${pwMsg.ok ? "text-up" : "text-down"}`}>{pwMsg.text}</p>}
          </div>
        </form>
      </Section>
    </div>
  );
}
