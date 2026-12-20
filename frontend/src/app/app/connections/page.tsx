"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft, CheckCircle2, CircleAlert, Copy, Download, KeyRound, Laptop, Link2, Loader2, Pause, Play, Plus,
  RefreshCw, RotateCcw, ShieldCheck, Trash2, Wallet, XCircle,
} from "lucide-react";
import { api } from "@/lib/api";
import { type Account, type Env, type Provider, STATUS, ago, money, toneClass } from "@/lib/brokers";

const PROVIDERS: { key: Provider; name: string; line: string }[] = [
  { key: "mt5", name: "MetaTrader 5", line: "Forex, gold and CFDs through your MT5 broker. Uses a free connector on your Windows PC." },
  { key: "binance", name: "Binance", line: "Crypto spot and USD-M futures. API key: read-only, or with spot trading if MarketMind may trade." },
  { key: "bybit", name: "Bybit", line: "Crypto (Unified account). API key: read-only, or with spot trading if MarketMind may trade." },
  { key: "okx", name: "OKX", line: "Crypto spot, swaps and futures. API key + passphrase: read-only, or with trade if MarketMind may trade." },
  { key: "paper", name: "Paper account", line: "Pretend money for practice. Ready at once, no broker needed." },
];

const KEY_STEPS: Record<"binance" | "bybit" | "okx", Record<Env, string[]>> = {
  binance: {
    live: ["Log in at binance.com → Profile → API Management → Create API → System generated.",
      "Name it “MarketMind”. Under permissions leave ONLY “Enable Reading” ticked.",
      "Never tick “Enable Withdrawals” — MarketMind refuses keys that can withdraw.",
      "Only if MarketMind may trade for you: also tick “Enable Spot & Margin Trading” (MarketMind never borrows) and limit the key to trusted IPs if you can.",
      "Copy the API Key and Secret Key."],
    demo: ["On Binance, switch to Demo Trading, then open API Management and create a key there.",
      "Leave only reading switched on, or also tick spot trading if MarketMind may place demo trades. Copy the API Key and Secret Key.",
      "Older spot-testnet keys (testnet.binance.vision) also work."],
  },
  bybit: {
    live: ["Log in at bybit.com → your profile → API → Create New Key → System-generated API Keys.",
      "Choose “Read-Only”. Or, only if MarketMind may trade: “Read-Write” with just Spot → Trade ticked.",
      "Do not give it Wallet → Withdraw. MarketMind refuses keys that can withdraw.",
      "Copy the API Key and Secret."],
    demo: ["On Bybit, switch to Demo Trading (top-right menu), then create an API key there.",
      "Choose “Read-Only”, or “Read-Write” with only Spot → Trade if MarketMind may place demo trades. Copy the API Key and Secret."],
  },
  okx: {
    live: ["Log in at okx.com → your profile → API → Create API key.",
      "Permissions: tick “Read” (and “Trade” only if MarketMind may trade). Never tick “Withdraw”.",
      "Set a passphrase and write it down — OKX needs it with every request.",
      "Copy the API key, Secret key and your passphrase."],
    demo: ["On OKX go to Trade → Demo trading, then Personal center → Demo Trading API → Create.",
      "Permissions: “Read” (and “Trade” if MarketMind may place demo trades). Set a passphrase and copy the key, secret and passphrase."],
  },
};

function Pill({ tone, children }: { tone: keyof typeof toneClass; children: React.ReactNode }) {
  return <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] ${toneClass[tone]}`}>{children}</span>;
}

function EnvBadge({ a }: { a: Pick<Account, "environment" | "provider"> }) {
  if (a.provider === "paper") return <Pill tone="faint">Paper</Pill>;
  return a.environment === "live" ? <Pill tone="down">Real money</Pill> : <Pill tone="faint">Demo</Pill>;
}

function Perms({ p }: { p: Account["permissions"] }) {
  const rows: [string, boolean | null | undefined, boolean][] = [
    ["Read balances", p.read, true], ["Place trades", p.trade, false], ["Withdraw money", p.withdraw, false],
  ];
  return (
    <ul className="mt-2 grid gap-1 text-xs sm:grid-cols-3">
      {rows.map(([k, v, good]) => (
        <li key={k} className="flex items-center gap-1.5">
          {v === null || v === undefined ? <CircleAlert className="h-3.5 w-3.5 text-faint" />
            : v === good ? <CheckCircle2 className="h-3.5 w-3.5 text-up" /> : v ? <CircleAlert className="h-3.5 w-3.5 text-warn" /> : <CheckCircle2 className="h-3.5 w-3.5 text-up" />}
          <span className="text-muted">{k}: {v === null || v === undefined ? "unknown" : v ? "yes" : "no"}</span>
        </li>
      ))}
    </ul>
  );
}

function CopyCode({ code }: { code: string }) {
  const [done, setDone] = useState(false);
  return (
    <div className="mt-2 flex items-center gap-2 rounded-xl border border-accent/40 bg-panel-2 p-2">
      <code className="min-w-0 flex-1 break-all px-1 text-xs">{code}</code>
      <button type="button" onClick={() => { navigator.clipboard?.writeText(code); setDone(true); }}
        className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-strong">
        <Copy className="h-3.5 w-3.5" />{done ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

function KeyForm({ account, onDone }: { account: Account; onDone: (a: Account, warnings: string[]) => void }) {
  const [key, setKey] = useState("");
  const [secret, setSecret] = useState("");
  const [pass, setPass] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const p = account.provider as "binance" | "bybit" | "okx";
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await api<{ ok: boolean; message?: string; warnings?: string[]; account: Account }>(`/connections/${account.id}/keys`,
        { method: "POST", body: { api_key: key.trim(), api_secret: secret.trim(), passphrase: p === "okx" ? pass : undefined } });
      setSecret(""); setPass("");
      if (r.ok) onDone(r.account, r.warnings ?? []);
      else setErr(r.message ?? "The key was not accepted.");
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const field = "mt-1.5 w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent";
  return (
    <div>
      <ol className="list-decimal space-y-1.5 pl-5 text-sm text-muted">
        {KEY_STEPS[p][account.environment].map((s) => <li key={s}>{s}</li>)}
      </ol>
      <form onSubmit={submit} className="mt-4 space-y-3" autoComplete="off">
        <div><label htmlFor="k" className="text-sm font-medium">API key</label>
          <input id="k" value={key} onChange={(e) => setKey(e.target.value)} className={field} spellCheck={false} autoComplete="off" /></div>
        <div><label htmlFor="s" className="text-sm font-medium">Secret key</label>
          <input id="s" type="password" value={secret} onChange={(e) => setSecret(e.target.value)} className={field} autoComplete="new-password" /></div>
        {p === "okx" && <div><label htmlFor="pp" className="text-sm font-medium">Passphrase</label>
          <input id="pp" type="password" value={pass} onChange={(e) => setPass(e.target.value)} className={field} autoComplete="new-password" /></div>}
        {err && <p role="alert" className="flex gap-1.5 text-sm text-down"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />{err}</p>}
        <button disabled={busy || key.trim().length < 8 || secret.trim().length < 8 || (p === "okx" && !pass)}
          className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}{busy ? "Checking with the exchange…" : "Check and save key"}
        </button>
        <p className="text-xs text-faint">The key is locked (encrypted) the moment it arrives. Only MarketMind&apos;s Frankfurt gateway can unlock it,
          the AI never sees it, and it is never shown again.</p>
      </form>
    </div>
  );
}

function Mt5Setup({ account, code }: { account: Account; code: string | null }) {
  return (
    <div className="space-y-3 text-sm">
      <ol className="list-decimal space-y-1.5 pl-5 text-muted">
        <li>Download the connector below and unzip it on your Windows PC.</li>
        <li>Install Python 3.12 (64-bit) from python.org — tick “Add python.exe to PATH”.</li>
        <li>Open MetaTrader 5 and log into this <b className="text-text">{account.environment === "live" ? "REAL" : "DEMO"}</b> account.</li>
        <li>Double-click <b className="text-text">run_connector.bat</b> and paste the code below when asked.</li>
      </ol>
      <a href="/downloads/marketmind-mt5-connector.zip" download
        className="inline-flex items-center gap-2 rounded-xl border border-line bg-panel-2 px-4 py-2.5 font-medium hover:border-accent">
        <Download className="h-4 w-4 text-accent" />Download MT5 connector (.zip)
      </a>
      {code ? (
        <div>
          <p className="font-medium">Your connector code <span className="font-normal text-warn">— shown once. Keep it private.</span></p>
          <CopyCode code={code} />
        </div>
      ) : <p className="text-xs text-faint">Lost the code? Use “New connector code” on the account card. The old one stops working at once.</p>}
      <p className="text-xs text-faint">The connector only reads. It never places trades and never sees your MT5 password.</p>
    </div>
  );
}

function Wizard({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const [provider, setProvider] = useState<Provider | null>(null);
  const [env, setEnv] = useState<Env>("demo");
  const [label, setLabel] = useState("");
  const [account, setAccount] = useState<Account | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!account || account.provider !== "mt5" || account.status === "connected") return;
    const t = setInterval(async () => {
      try {
        const r = await api<{ accounts: Account[] }>("/connections");
        const a = r.accounts.find((x) => x.id === account.id);
        if (a && a.status !== account.status) { setAccount(a); onChanged(); }
      } catch { /* keep waiting */ }
    }, 10000);
    return () => clearInterval(t);
  }, [account, onChanged]);

  async function create() {
    if (!provider) return;
    setBusy(true); setErr("");
    try {
      const r = await api<{ account: Account; connector_token: string | null }>("/connections", { method: "POST", body: { provider, environment: env, label } });
      setAccount(r.account); setCode(r.connector_token); onChanged();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }

  const step = !provider ? 1 : !account ? 2 : 3;
  return (
    <section className="rounded-2xl border border-accent/40 bg-panel p-4 sm:p-5" aria-label="Add a connection">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          {step > 1 && !account && <button onClick={() => setProvider(null)} aria-label="Back" className="rounded-lg p-1 text-faint hover:text-text"><ArrowLeft className="h-4 w-4" /></button>}
          <h2 className="font-semibold">Add a connection</h2>
        </div>
        <span className="text-xs text-faint">Step {step} of 3</span>
      </div>

      {step === 1 && (
        <ul className="mt-4 grid gap-2 sm:grid-cols-2">
          {PROVIDERS.map((p) => (
            <li key={p.key}>
              <button onClick={() => { setProvider(p.key); setLabel(p.name); }}
                className="h-full w-full rounded-xl border border-line bg-panel-2 p-3 text-left hover:border-accent">
                <span className="flex items-center gap-2 font-medium">{p.key === "mt5" ? <Laptop className="h-4 w-4 text-accent" /> : p.key === "paper" ? <Wallet className="h-4 w-4 text-accent" /> : <Link2 className="h-4 w-4 text-accent" />}{p.name}</span>
                <span className="mt-1 block text-xs text-muted">{p.line}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {step === 2 && provider && (
        <div className="mt-4 space-y-4">
          {provider !== "paper" && (
            <fieldset>
              <legend className="text-sm font-medium">Which kind of account?</legend>
              <div className="mt-2 grid grid-cols-2 gap-2">
                {(["demo", "live"] as Env[]).map((e) => (
                  <button key={e} type="button" onClick={() => setEnv(e)}
                    className={`rounded-xl border p-3 text-left text-sm ${env === e ? "border-accent bg-accent/10" : "border-line bg-panel-2"}`}>
                    <span className="font-medium">{e === "demo" ? "Demo" : "Real money"}</span>
                    <span className="mt-0.5 block text-xs text-muted">{e === "demo" ? "Practice money from the broker." : "Your actual funds. Read-only until you unlock real money."}</span>
                  </button>
                ))}
              </div>
            </fieldset>
          )}
          <div>
            <label htmlFor="lb" className="text-sm font-medium">Name for this account</label>
            <input id="lb" value={label} maxLength={80} onChange={(e) => setLabel(e.target.value)}
              className="mt-1.5 w-full rounded-xl border border-line bg-panel-2 px-3 py-2.5 text-sm outline-none focus:border-accent" />
          </div>
          {err && <p role="alert" className="text-sm text-down">{err}</p>}
          <button onClick={create} disabled={busy || !label.trim()}
            className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong disabled:opacity-50">
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}{provider === "paper" ? "Create paper account" : "Continue"}
          </button>
        </div>
      )}

      {step === 3 && account && (
        <div className="mt-4">
          {account.status === "connected" ? (
            <div className="space-y-3">
              <p className="flex items-center gap-2 font-medium text-up"><CheckCircle2 className="h-5 w-5" />{account.label} is connected.</p>
              {account.summary && <p className="text-sm text-muted">Equity {money(account.summary.equity, account.currency ?? "USD")} · {account.summary.positions} open position(s).</p>}
              {account.provider !== "paper" && account.provider !== "mt5" && <Perms p={account.permissions} />}
              {(warnings ?? []).map((w) => <p key={w} className="flex gap-1.5 text-sm text-warn"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />{w}</p>)}
              <button onClick={onClose} className="rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong">Done</button>
            </div>
          ) : account.provider === "mt5" ? (
            <>
              <Mt5Setup account={account} code={code} />
              {account.status === "error" && account.last_error && <p className="mt-3 text-sm text-down">{account.last_error}</p>}
              <p className="mt-4 flex items-center gap-2 text-sm text-muted"><Loader2 className="h-4 w-4 animate-spin" />Waiting for the connector to send its first update…</p>
              <button onClick={onClose} className="mt-3 text-sm text-faint hover:text-text">Finish later</button>
            </>
          ) : (
            <KeyForm account={account} onDone={(a, w) => { setAccount(a); setWarnings(w); onChanged(); }} />
          )}
        </div>
      )}
      {step < 3 && <button onClick={onClose} className="mt-4 text-sm text-faint hover:text-text">Cancel</button>}
    </section>
  );
}

function AccountCard({ a, onChanged }: { a: Account; onChanged: () => void }) {
  const [open, setOpen] = useState<"" | "key" | "code" | "remove" | "reset">("");
  const [code, setCode] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const st = STATUS[a.status];

  async function act(fn: () => Promise<unknown>) {
    setBusy(true); setMsg("");
    try { await fn(); onChanged(); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  }
  const sync = () => act(async () => { const r = await api<{ message: string }>(`/connections/${a.id}/sync`, { method: "POST" }); setMsg(r.message); });
  const btn = "inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-xs hover:border-accent disabled:opacity-50";

  return (
    <li className="rounded-2xl border border-line bg-panel p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-medium">{a.label}</p>
          <p className="text-xs text-faint">{a.provider_name}{a.account_ref ? ` · ${a.account_ref}` : ""}{a.server ? ` · ${a.server}` : ""}{a.key_hint ? ` · key ${a.key_hint}` : ""}</p>
        </div>
        <div className="flex flex-wrap gap-1.5"><EnvBadge a={a} /><Pill tone={a.stale && a.status === "connected" ? "warn" : st.tone}>{a.stale && a.status === "connected" ? "Data is old" : st.text}</Pill></div>
      </div>

      {a.summary && (
        <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
          <div className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">Equity</dt><dd className="num mt-0.5">{money(a.summary.equity, a.currency ?? "USD")}</dd></div>
          <div className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">Open P/L</dt>
            <dd className={`num mt-0.5 ${(a.summary.unrealized_pl ?? 0) < 0 ? "text-down" : (a.summary.unrealized_pl ?? 0) > 0 ? "text-up" : ""}`}>{money(a.summary.unrealized_pl, a.currency ?? "USD")}</dd></div>
          <div className="rounded-lg bg-panel-2 px-3 py-2"><dt className="text-xs text-faint">Positions</dt><dd className="num mt-0.5">{a.summary.positions}</dd></div>
        </dl>
      )}
      <p className="mt-2 text-xs text-faint">Last update: {ago(a.last_sync_at)}{a.provider === "mt5" && a.status === "connected" ? " · updates every minute while the connector runs" : ""}</p>
      {a.last_error && <p className="mt-2 flex gap-1.5 text-sm text-down"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />{a.last_error}</p>}
      {a.warnings.map((w) => <p key={w} className="mt-2 flex gap-1.5 text-xs text-warn"><CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />{w}</p>)}
      {a.summary?.issues.map((i) => <p key={i} className="mt-2 flex gap-1.5 text-xs text-warn"><CircleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />{i}</p>)}

      <div className="mt-3 flex flex-wrap gap-2">
        {["binance", "bybit", "okx"].includes(a.provider) && a.status !== "disabled" && (a.key_hint
          ? <button disabled={busy} onClick={sync} className={btn}><RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />Sync now</button>
          : null)}
        {["binance", "bybit", "okx"].includes(a.provider) && <button onClick={() => setOpen(open === "key" ? "" : "key")} className={btn}><KeyRound className="h-3.5 w-3.5" />{a.key_hint ? "Replace key" : "Add API key"}</button>}
        {a.provider === "mt5" && <button onClick={() => setOpen(open === "code" ? "" : "code")} className={btn}><Laptop className="h-3.5 w-3.5" />Connector setup</button>}
        {a.provider === "paper" && <button onClick={() => setOpen(open === "reset" ? "" : "reset")} className={btn}><RotateCcw className="h-3.5 w-3.5" />Reset balance</button>}
        {a.provider !== "paper" && <button disabled={busy} onClick={() => act(() => api(`/connections/${a.id}`, { method: "PATCH", body: { paused: a.status !== "disabled" } }))} className={btn}>
          {a.status === "disabled" ? <><Play className="h-3.5 w-3.5" />Resume</> : <><Pause className="h-3.5 w-3.5" />Pause</>}</button>}
        <button onClick={() => setOpen(open === "remove" ? "" : "remove")} className={`${btn} hover:border-down hover:text-down`}><Trash2 className="h-3.5 w-3.5" />Remove</button>
      </div>
      {msg && <p className="mt-2 text-xs text-muted">{msg}</p>}

      {open === "key" && <div className="mt-4 border-t border-line pt-4"><KeyForm account={a} onDone={() => { setOpen(""); onChanged(); }} /></div>}
      {open === "code" && (
        <div className="mt-4 border-t border-line pt-4">
          <Mt5Setup account={a} code={code} />
          <button disabled={busy} onClick={() => act(async () => setCode((await api<{ connector_token: string }>(`/connections/${a.id}/connector-token`, { method: "POST" })).connector_token))}
            className={`${btn} mt-3`}><KeyRound className="h-3.5 w-3.5" />New connector code</button>
          {code && <p className="mt-2 text-xs text-warn">The old code no longer works. Delete connector_config.json on your PC and start the connector again.</p>}
        </div>
      )}
      {open === "reset" && (
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4 text-sm">
          <span className="text-muted">Start again with</span>
          {[1000, 10000, 100000].map((b) => (
            <button key={b} disabled={busy} onClick={() => act(async () => { await api(`/connections/${a.id}/paper-reset`, { method: "POST", body: { balance: b } }); setOpen(""); })} className={btn}>{money(b, "USD", 0)}</button>
          ))}
        </div>
      )}
      {open === "remove" && (
        <div className="mt-4 border-t border-line pt-4 text-sm">
          <p className="text-muted">Remove “{a.label}”? Its locked key, connector codes and copied history are deleted from MarketMind. Nothing changes at your broker.
            {a.provider !== "paper" && a.provider !== "mt5" && " Also delete the API key at the exchange."}</p>
          <div className="mt-2 flex gap-2">
            <button disabled={busy} onClick={() => act(() => api(`/connections/${a.id}`, { method: "DELETE" }))} className="rounded-lg bg-down px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">Yes, remove</button>
            <button onClick={() => setOpen("")} className={btn}>Keep it</button>
          </div>
        </div>
      )}
    </li>
  );
}

export default function ConnectionsPage() {
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [gatewayReady, setGatewayReady] = useState(true);
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    api<{ accounts: Account[]; gateway_ready: boolean }>("/connections")
      .then((r) => { setAccounts(r.accounts); setGatewayReady(r.gateway_ready); }).catch((e) => setErr(e.message));
  }, []);
  useEffect(load, [load]);

  return (
    <div className="mx-auto max-w-4xl space-y-5 px-4 py-6 sm:px-6 lg:py-10">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Connections</h1>
          <p className="mt-1 text-sm text-muted">Link your MetaTrader 5, Binance, Bybit and OKX accounts, or use a paper account.</p>
        </div>
        {!adding && <button onClick={() => setAdding(true)} className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong"><Plus className="h-4 w-4" />Add connection</button>}
      </div>

      <div className="flex gap-3 rounded-2xl border border-up/25 bg-up/5 p-4 text-sm">
        <ShieldCheck className="h-5 w-5 shrink-0 text-up" />
        <ul className="space-y-1 text-muted">
          <li><b className="text-text">Read-only until you say so.</b> Demo accounts trade only after you switch trading on in the <Link href="/app/risk" className="text-accent hover:underline">Risk Centre</Link>. Real money needs the unlock checklist there.</li>
          <li><b className="text-text">No withdrawals, ever.</b> Keys that can withdraw money are refused and deleted.</li>
          <li><b className="text-text">Your broker is the source of truth.</b> If numbers differ, the broker&apos;s figures win.</li>
        </ul>
      </div>
      {!gatewayReady && <p className="rounded-xl border border-warn/30 bg-warn/10 p-3 text-sm text-warn">The exchange gateway is not set up yet, so Binance, Bybit and OKX can&apos;t be added. MT5 and paper accounts still work.</p>}
      {err && <p className="text-sm text-down">{err}</p>}

      {adding && <Wizard onClose={() => { setAdding(false); load(); }} onChanged={load} />}

      {accounts === null ? <p className="flex items-center gap-2 text-sm text-faint"><Loader2 className="h-4 w-4 animate-spin" />Loading…</p>
        : accounts.length === 0 && !adding ? (
          <div className="rounded-2xl border border-dashed border-line p-8 text-center">
            <Link2 className="mx-auto h-8 w-8 text-accent" />
            <p className="mt-3 font-medium">No accounts connected yet</p>
            <p className="mt-1 text-sm text-muted">Start with a paper account or a demo account — it takes about two minutes.</p>
            <button onClick={() => setAdding(true)} className="mt-4 rounded-xl bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-strong">Add your first connection</button>
          </div>
        ) : (
          <ul className="space-y-3">{accounts.map((a) => <AccountCard key={a.id} a={a} onChanged={load} />)}</ul>
        )}
      {accounts && accounts.length > 0 && <p className="text-center text-sm"><Link href="/app/portfolio" className="text-accent hover:underline">See everything together on the Portfolio page →</Link></p>}
    </div>
  );
}
