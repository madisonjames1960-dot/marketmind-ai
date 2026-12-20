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

      <Section title="Operating mode" desc="How trade ideas are handled. Real-money trades always wait for your tap, whatever the mode.">
        <div className="grid gap-2 sm:grid-cols-2">
          {Object.entries(s.modes).map(([key, m]) => (
            <button key={key} type="button" disabled={!m.available || s.operating_mode === key} onClick={() => save({ operating_mode: key })}
              className={`rounded-xl border p-3.5 text-left ${s.operating_mode === key ? "border-up/40 bg-up/5" : "border-line bg-panel-2 hover:border-accent"} ${!m.available ? "opacity-70" : ""}`}>
              <div className="flex items-center justify-between">
                <p className="text-sm font-medium">{m.label}</p>
                {s.operating_mode === key ? <span className="text-[11px] text-up">Active</span>
                  : !m.available && <span className="flex items-center gap-1 text-[11px] text-faint"><Lock className="h-3 w-3" />Phase {m.unlocks_in_phase}</span>}
              </div>
              <p className="mt-1 text-xs text-muted">{m.description}</p>
            </button>
          ))}
        </div>
      </Section>

      <RiskLimits s={s} save={save} />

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

function RiskLimits({ s, save }: { s: Settings; save: (p: Partial<Settings>) => Promise<void> }) {
  const [v, setV] = useState({ risk: String(s.risk_per_trade_pct), day: String(s.daily_loss_limit_pct), week: String(s.weekly_loss_limit_pct),
    month: String(s.monthly_review_pct), pos: String(s.max_positions) });
  const field = "num mt-1 w-full rounded-lg border border-line bg-panel px-2.5 py-2 text-sm outline-none focus:border-accent";
  const rows: [keyof typeof v, string, string][] = [["risk", "Risk per trade (%)", "0.05–2"], ["day", "Daily loss limit (%)", "0.25–10"],
    ["week", "Weekly loss limit (%)", "0.5–20"], ["month", "Monthly review at (% drop)", "1–30"], ["pos", "Max open positions", "1–10"]];
  return (
    <Section title="Risk limits" desc="The risk engine blocks any trade that breaks these. Hitting the daily or weekly limit stops trading automatically.">
      <form onSubmit={(e) => { e.preventDefault(); save({ risk_per_trade_pct: Number(v.risk), daily_loss_limit_pct: Number(v.day),
        weekly_loss_limit_pct: Number(v.week), monthly_review_pct: Number(v.month), max_positions: Number(v.pos) }); }}>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {rows.map(([k, label, range]) => (
            <label key={k} className="rounded-lg bg-panel-2 px-3 py-2.5">
              <span className="text-xs text-faint">{label}</span>
              <input inputMode="decimal" value={v[k]} onChange={(e) => setV({ ...v, [k]: e.target.value })} className={field} />
              <span className="mt-1 block text-[11px] text-faint">Allowed {range}</span>
            </label>
          ))}
          <div className="rounded-lg bg-panel-2 px-3 py-2.5">
            <span className="text-xs text-faint">Leverage</span>
            <button type="button" onClick={() => save({ leverage_enabled: !s.leverage_enabled })}
              className={`mt-1 w-full rounded-lg border px-2.5 py-2 text-sm ${s.leverage_enabled ? "border-warn/40 text-warn" : "border-line"}`}>
              {s.leverage_enabled ? "On — tap to switch off" : "Off — tap to switch on"}</button>
            <span className="mt-1 block text-[11px] text-faint">Off = a trade can&apos;t be bigger than your account. Forex on a small account needs it on (the smallest lot is about $1,000).</span>
          </div>
        </div>
        <button className="mt-3 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong">Save limits</button>
      </form>
    </Section>
  );
}
