"use client";
import { useCallback, useEffect, useState } from "react";
import { ShieldCheck, UserCheck, UserX, Users } from "lucide-react";
import { Confirm, inputCls } from "@/components/trading/parts";
import { api } from "@/lib/api";
import { useUser } from "@/lib/user";

type Person = { id: string; name: string; email: string; status: "owner" | "approved" | "waiting" | "blocked"; joined_at: string;
  approved_at: string | null; last_login_at: string | null; accounts: number; real_money_accounts: number; open_trades: number };
type Platform = { signups_open: boolean; max_users: number; others_real_money: boolean; signals_on: boolean; limit_ai: number;
  limit_academy: number; limit_lab: number; limit_mind: number; users: number; phone_alerts_ready: boolean };

const btn = "inline-flex items-center justify-center gap-1.5 rounded-xl border border-line px-3 py-2 text-sm hover:border-faint disabled:opacity-50";
const btnMain = "inline-flex items-center justify-center gap-1.5 rounded-xl bg-accent px-3.5 py-2 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50";
const TONE: Record<Person["status"], string> = { owner: "border-accent/40 bg-accent-soft text-accent", approved: "border-up/30 bg-up/10 text-up",
  waiting: "border-warn/30 bg-warn/10 text-warn", blocked: "border-down/30 bg-down/10 text-down" };
const LABEL: Record<Person["status"], string> = { owner: "You (owner)", approved: "Approved", waiting: "Waiting", blocked: "Blocked" };

function day(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "never";
}

function Switch({ label, note, on, onChange }: { label: string; note: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-start justify-between gap-4 py-3">
      <span><span className="block text-sm">{label}</span><span className="block text-xs text-faint">{note}</span></span>
      <input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} className="mt-1 h-5 w-5 shrink-0 accent-[var(--color-accent)]" />
    </label>
  );
}

export default function AdminPage() {
  const { user } = useUser();
  const [people, setPeople] = useState<Person[] | null>(null);
  const [p, setP] = useState<Platform | null>(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState("");
  const [ask, setAsk] = useState<{ kind: "block" | "real"; person?: Person } | null>(null);

  const load = useCallback(() => Promise.all([
    api<{ users: Person[] }>("/admin/users").then((x) => setPeople(x.users)),
    api<Platform>("/admin/platform").then(setP),
  ]).catch((e) => setErr(e.message)), []);
  useEffect(() => { if (user.is_owner) load(); }, [load, user.is_owner]);

  if (!user.is_owner) return <div className="mx-auto max-w-3xl px-4 py-10 text-sm text-muted">Only the owner can open this page.</div>;
  if (err && !p) return <div className="mx-auto max-w-3xl px-4 py-10 text-sm text-down">{err}</div>;
  if (!people || !p) return <div className="mx-auto max-w-3xl px-4 py-10 text-sm text-muted">Loading…</div>;

  async function act(id: string, path: string, body?: unknown) {
    setBusy(id); setErr("");
    try { await api(`/admin/users/${id}/${path}`, { method: "POST", body }); await load(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(""); setAsk(null); }
  }
  async function save(next: Platform, note = "Saved.") {
    setMsg(""); setErr("");
    try {
      const { users: _u, phone_alerts_ready: _r, ...body } = next;
      void _u; void _r;
      setP(await api<Platform>("/admin/platform", { method: "PUT", body }));
      setMsg(note);
    } catch (e) { setErr((e as Error).message); } finally { setAsk(null); }
  }
  const waiting = people.filter((x) => x.status === "waiting").length;
  const num = (k: keyof Platform, label: string, max: number) => (
    <label className="block">
      <span className="text-xs text-faint">{label}</span>
      <input type="number" min={0} max={max} value={p[k] as number} onChange={(e) => setP({ ...p, [k]: Math.max(0, Math.min(max, Number(e.target.value) || 0)) })}
        className={`${inputCls} mt-1`} />
    </label>
  );

  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><Users className="h-5 w-5 text-accent" /></div>
        <div className="min-w-0">
          <h1 className="text-2xl font-semibold tracking-tight">Admin</h1>
          <p className="mt-1 text-sm leading-relaxed text-muted">Approve who can use MarketMind and set what other users may do. You never see anyone&apos;s keys, chats, files or trades here, only counts.</p>
        </div>
      </div>
      {err && <p className="mt-4 rounded-xl border border-down/30 bg-down/10 p-3 text-sm text-down">{err}</p>}

      <section className="mt-6 rounded-2xl border border-line bg-panel p-4 sm:p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-base font-semibold">People</h2>
          <p className="text-xs text-faint">{p.users} active of {p.max_users} allowed · {waiting} waiting</p>
        </div>
        <ul className="mt-3 divide-y divide-line-soft">
          {people.map((x) => (
            <li key={x.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
              <div className="min-w-0">
                <p className="flex flex-wrap items-center gap-2 text-sm font-medium">{x.name}
                  <span className={`rounded-full border px-2 py-0.5 text-[11px] font-normal ${TONE[x.status]}`}>{LABEL[x.status]}</span></p>
                <p className="truncate text-xs text-faint">{x.email}</p>
                <p className="text-xs text-faint">Joined {day(x.joined_at)} · last in {day(x.last_login_at)} · {x.accounts} account{x.accounts === 1 ? "" : "s"}
                  {x.real_money_accounts ? ` · ${x.real_money_accounts} real money` : ""}{x.open_trades ? ` · ${x.open_trades} open trade${x.open_trades === 1 ? "" : "s"}` : ""}</p>
              </div>
              {x.status !== "owner" && (
                <div className="flex shrink-0 gap-2">
                  {x.status === "waiting" && <button disabled={busy === x.id} onClick={() => act(x.id, "approve")} className={btnMain}><UserCheck className="h-4 w-4" />Approve</button>}
                  {x.status !== "blocked"
                    ? <button disabled={busy === x.id} onClick={() => setAsk({ kind: "block", person: x })} className={btn}><UserX className="h-4 w-4" />Block</button>
                    : <button disabled={busy === x.id} onClick={() => act(x.id, "active", { active: true })} className={btn}>Unblock</button>}
                </div>
              )}
            </li>
          ))}
        </ul>
      </section>

      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="text-base font-semibold">Sign-ups and safety</h2>
          <div className="mt-1 divide-y divide-line-soft">
            <Switch label="Sign-ups open" note="New accounts still wait for your approval." on={p.signups_open} onChange={(v) => save({ ...p, signups_open: v })} />
            <Switch label="Signals on" note="Send signals from your proven studies to everyone approved." on={p.signals_on} onChange={(v) => save({ ...p, signals_on: v })} />
            <Switch label="Real money for other users" note="Off: only you can unlock real money. On: others can too, through their own checklist and password." on={p.others_real_money}
              onChange={(v) => v ? setAsk({ kind: "real" }) : save({ ...p, others_real_money: false })} />
          </div>
          <div className="mt-3">{num("max_users", "Most people allowed (you included)", 10000)}</div>
          {!p.phone_alerts_ready && <p className="mt-3 text-xs text-warn">Phone alerts aren&apos;t set up on the server yet. Alerts still show in the bell.</p>}
        </section>

        <section className="rounded-2xl border border-line bg-panel p-4 sm:p-5">
          <h2 className="text-base font-semibold">Daily limits for other users</h2>
          <p className="mt-1 text-xs text-faint">Everyone shares your free AI and price data allowance. You have no limit. 0 switches that feature off for others.</p>
          <div className="mt-3 grid grid-cols-2 gap-3">
            {num("limit_ai", "AI questions a day", 1000)}
            {num("limit_academy", "Academy items a day", 100)}
            {num("limit_lab", "Strategy Lab tests a day", 100)}
            {num("limit_mind", "Market Mind studies a day", 50)}
          </div>
        </section>
      </div>
      <div className="mt-4 flex items-center gap-3">
        <button onClick={() => save(p, "Limits saved.")} className={btnMain}><ShieldCheck className="h-4 w-4" />Save limits</button>
        {msg && <p className="text-sm text-muted">{msg}</p>}
      </div>

      {ask?.kind === "block" && ask.person && (
        <Confirm title={`Block ${ask.person.name}?`} confirmLabel="Block" danger busy={busy === ask.person.id}
          onConfirm={() => act(ask.person!.id, "active", { active: false })} onCancel={() => setAsk(null)}>
          <p>They are signed out everywhere and can&apos;t sign in. Their emergency stop turns on, so no new trades start. Open trades keep their stop-losses.</p>
          <p>Nothing of theirs is deleted. You can unblock them later.</p>
        </Confirm>
      )}
      {ask?.kind === "real" && (
        <Confirm title="Allow real money for other users?" confirmLabel="Allow" danger onConfirm={() => save({ ...p, others_real_money: true }, "Real money is now allowed for other users.")}
          onCancel={() => setAsk(null)}>
          <p>Each person still has to pass their own checklist (5 practice trades, a demo trade, the watcher, small caps) and type their password.</p>
          <p>Their trades are their own responsibility, but they run on your platform. You can switch this off at any time; new real trades then stop.</p>
        </Confirm>
      )}
    </div>
  );
}
