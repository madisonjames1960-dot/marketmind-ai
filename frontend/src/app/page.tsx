import Link from "next/link";
import {
  ArrowRight, BookOpen, Bot, BrainCircuit, CandlestickChart, CircleSlash, FlaskConical, Globe2, Link2, Newspaper,
  ShieldCheck, ShieldHalf, Wrench,
} from "lucide-react";
import { Logo } from "@/components/Logo";

const markets = ["Forex", "Gold & Silver", "Oil & Gas", "Bitcoin & Ethereum", "Altcoins", "Meme coins", "US & global stocks", "ETFs & Indices", "Futures & Options"];

const features = [
  { icon: Globe2, title: "Scans every market", text: "Compares forex, commodities, crypto, meme coins, stocks and ETFs side by side — not just one pair." },
  { icon: CandlestickChart, title: "Weekly outlook", text: "Every Sunday: where to focus, what to avoid, upcoming events and the risks. Refreshed Monday and during the week." },
  { icon: Bot, title: "AI analyst you can question", text: "Ask why, challenge it, compare markets. It checks real data with tools before it answers." },
  { icon: FlaskConical, title: "Strategy lab", text: "Test a strategy on past data with real fees and slippage before a single dollar is risked." },
  { icon: BookOpen, title: "Learns from your material", text: "Send YouTube lessons, PDFs and notes. It turns them into clear rules it can test." },
  { icon: Link2, title: "Connects your accounts", text: "MetaTrader 5, Binance, Coinbase, Interactive Brokers. Read-only first. Never withdrawal access." },
];

const steps = [
  { n: "01", title: "Research", text: "Prices, news, economic events and social talk across all markets." },
  { n: "02", title: "Score", text: "Each market gets a 100-point score from real measurements — not AI guesses." },
  { n: "03", title: "Validate", text: "A setup must match a strategy that passed backtests and paper trading." },
  { n: "04", title: "Risk check", text: "A separate safety engine checks size, loss limits and costs. It can say no." },
  { n: "05", title: "Act or wait", text: "Trade inside your limits — or tell you that no trade is the better choice." },
];

const rules = [
  { icon: Globe2, title: "Research is independent of trading",
    text: "The weekly intelligence studies the whole market list — even markets you have no account for. It can't place orders. It only reports." },
  { icon: Wrench, title: "The AI uses real tools",
    text: "It looks up prices, your settings, your portfolio and trade records before answering. Each reply shows which tools it used." },
  { icon: ShieldHalf, title: "Safe even if the AI fails",
    text: "The risk engine is plain code with no AI inside. Stop-losses sit at your broker, so a trade is protected even if our server goes down." },
];

const modes = [
  { name: "Research only", text: "Analysis and reports. No orders.", tag: "Default" },
  { name: "Paper trading", text: "Practice with pretend money." },
  { name: "Approval-based", text: "AI proposes. You approve each trade." },
  { name: "Fully autonomous", text: "Trades inside your limits after every safety test passes.", tag: "Locked until tested" },
];

function ExampleReport() {
  const rows = [
    { m: "Gold (XAU/USD)", s: 78, b: "Bullish bias", c: "text-up" },
    { m: "EUR/USD", s: 64, b: "Range", c: "text-muted" },
    { m: "Bitcoin", s: 59, b: "Weakening", c: "text-warn" },
    { m: "Meme coins", s: 31, b: "Avoid", c: "text-down" },
  ];
  return (
    <div className="relative rounded-2xl border border-line bg-panel/90 p-5 shadow-2xl shadow-black/40 backdrop-blur">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <p className="text-xs uppercase tracking-wider text-faint">Weekly Outlook</p>
          <p className="text-sm font-medium">Where to focus this week</p>
        </div>
        <span className="rounded-full border border-warn/30 bg-warn/10 px-2.5 py-1 text-[11px] font-medium text-warn">Example layout · not live data</span>
      </div>
      <div className="space-y-2.5">
        {rows.map((r) => (
          <div key={r.m} className="flex items-center gap-3 rounded-lg border border-line-soft bg-panel-2 px-3 py-2.5">
            <span className="w-28 shrink-0 truncate text-sm sm:w-32">{r.m}</span>
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line">
              <div className="h-full rounded-full bg-accent" style={{ width: `${r.s}%`, opacity: 0.35 + r.s / 160 }} />
            </div>
            <span className="num w-8 text-right text-sm">{r.s}</span>
            <span className={`hidden w-24 text-right text-xs sm:block ${r.c}`}>{r.b}</span>
          </div>
        ))}
      </div>
      <div className="mt-4 rounded-lg border border-line-soft bg-ink/60 p-3 text-xs leading-relaxed text-muted">
        <span className="font-medium text-text">Why gold leads: </span>
        strong trend, tight spreads, falling volatility. <span className="text-warn">Against it:</span> US jobs report Friday.
        Score is calculated by code from measured data.
      </div>
    </div>
  );
}

export default function Home() {
  return (
    <div className="min-h-dvh overflow-x-hidden">
      {/* Nav */}
      <header className="sticky top-0 z-30 border-b border-line-soft bg-ink/80 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <Link href="/" aria-label="MarketMind AI home"><Logo /></Link>
          <nav className="hidden items-center gap-7 text-sm text-muted md:flex">
            <a href="#how" className="hover:text-text">How it works</a>
            <a href="#safety" className="hover:text-text">Safety</a>
            <a href="#modes" className="hover:text-text">Trading modes</a>
          </nav>
          <div className="flex items-center gap-2">
            <Link href="/login" className="rounded-lg px-3 py-2 text-sm text-muted hover:text-text">Log in</Link>
            <Link href="/register" className="rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-white hover:bg-accent-strong">Create account</Link>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="relative">
        <div className="grid-bg pointer-events-none absolute inset-0" />
        <div className="pointer-events-none absolute left-1/2 top-0 h-[420px] w-[720px] -translate-x-1/2 rounded-full bg-accent/10 blur-[120px]" />
        <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-5 pb-20 pt-16 md:pt-24 lg:grid-cols-[1.1fr_1fr]">
          <div className="fade-up">
            <p className="mb-5 inline-flex items-center gap-2 rounded-full border border-line bg-panel px-3 py-1 text-xs text-muted">
              <BrainCircuit className="h-3.5 w-3.5 text-accent" /> AI market research + trading desk
            </p>
            <h1 className="text-4xl font-semibold leading-[1.08] tracking-tight sm:text-5xl lg:text-[3.4rem]">
              Know where the market is worth your money — <span className="text-accent">and when it isn&apos;t.</span>
            </h1>
            <p className="mt-6 max-w-xl text-lg leading-relaxed text-muted">
              MarketMind AI studies forex, gold, crypto, meme coins, stocks and more. It tells you where the best chances are this week,
              explains why with sources, and only trades when your rules and risk limits say yes.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link href="/register" className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-3 font-medium text-white hover:bg-accent-strong">
                Create your account <ArrowRight className="h-4 w-4" />
              </Link>
              <Link href="/login" className="rounded-xl border border-line bg-panel px-5 py-3 font-medium hover:border-faint">Log in</Link>
            </div>
            <p className="mt-6 flex items-center gap-2 text-sm text-faint">
              <ShieldCheck className="h-4 w-4 text-up" /> Starts in research-only mode. Live trading is off until you switch it on.
            </p>
          </div>
          <div className="fade-up [animation-delay:120ms]"><ExampleReport /></div>
        </div>
      </section>

      {/* Markets strip */}
      <section className="border-y border-line-soft bg-panel/50">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-2 px-5 py-5">
          <span className="mr-2 text-xs uppercase tracking-wider text-faint">Markets covered</span>
          {markets.map((m) => (
            <span key={m} className="rounded-full border border-line bg-panel-2 px-3 py-1 text-xs text-muted">{m}</span>
          ))}
        </div>
      </section>

      {/* Features */}
      <section className="mx-auto max-w-6xl px-5 py-20">
        <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">A full research team, in one app</h2>
        <p className="mt-3 max-w-2xl text-muted">Ten specialist AI analysts — forex, crypto, meme coin safety, stocks, news, social, strategy, risk — led by one coordinator.</p>
        <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {features.map((f) => (
            <div key={f.title} className="rounded-2xl border border-line bg-panel p-6 transition hover:border-faint">
              <f.icon className="h-5 w-5 text-accent" />
              <h3 className="mt-4 font-medium">{f.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted">{f.text}</p>
            </div>
          ))}
        </div>
      </section>

      {/* How it works */}
      <section id="how" className="border-t border-line-soft bg-panel/40">
        <div className="mx-auto max-w-6xl px-5 py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">How a decision is made</h2>
          <p className="mt-3 max-w-2xl text-muted">Every idea passes five gates. If any gate says no, nothing happens.</p>
          <ol className="mt-10 grid gap-4 md:grid-cols-5">
            {steps.map((s, i) => (
              <li key={s.n} className="relative rounded-2xl border border-line bg-panel p-5">
                <span className="num text-xs text-accent">{s.n}</span>
                <h3 className="mt-2 font-medium">{s.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-muted">{s.text}</p>
                {i < steps.length - 1 && <ArrowRight className="absolute -right-3 top-1/2 hidden h-4 w-4 -translate-y-1/2 text-faint md:block" />}
              </li>
            ))}
          </ol>
          <div className="mt-6 flex items-start gap-3 rounded-xl border border-line bg-ink/60 p-4 text-sm text-muted">
            <CircleSlash className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
            <p>When nothing is good enough, MarketMind says so: <span className="text-text">&ldquo;No sufficiently attractive opportunity. Staying out is the better choice.&rdquo;</span> It never trades just to stay busy.</p>
          </div>
        </div>
      </section>

      {/* Safety rules */}
      <section id="safety" className="mx-auto max-w-6xl px-5 py-20">
        <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">Three rules we never break</h2>
        <div className="mt-10 grid gap-4 md:grid-cols-3">
          {rules.map((r) => (
            <div key={r.title} className="rounded-2xl border border-line bg-gradient-to-b from-panel-2 to-panel p-6">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-accent/30 bg-accent-soft"><r.icon className="h-5 w-5 text-accent" /></div>
              <h3 className="mt-4 font-medium">{r.title}</h3>
              <p className="mt-2 text-sm leading-relaxed text-muted">{r.text}</p>
            </div>
          ))}
        </div>
        <div className="mt-6 grid gap-3 text-sm text-muted sm:grid-cols-2 lg:grid-cols-4">
          {["Starts with 0.25% risk per trade", "Daily 1% and weekly 2% loss limits", "Emergency stop on every screen", "Every decision recorded and explained"].map((t) => (
            <div key={t} className="flex items-center gap-2 rounded-lg border border-line-soft bg-panel px-3 py-2.5"><ShieldCheck className="h-4 w-4 shrink-0 text-up" />{t}</div>
          ))}
        </div>
      </section>

      {/* Modes */}
      <section id="modes" className="border-t border-line-soft bg-panel/40">
        <div className="mx-auto max-w-6xl px-5 py-20">
          <h2 className="text-2xl font-semibold tracking-tight sm:text-3xl">You choose how much control to give</h2>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {modes.map((m, i) => (
              <div key={m.name} className="rounded-2xl border border-line bg-panel p-5">
                <div className="flex items-center justify-between">
                  <span className="num text-xs text-faint">Mode {String.fromCharCode(65 + i)}</span>
                  {m.tag && <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[11px] text-accent">{m.tag}</span>}
                </div>
                <h3 className="mt-3 font-medium">{m.name}</h3>
                <p className="mt-1.5 text-sm text-muted">{m.text}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="mx-auto max-w-6xl px-5 py-20">
        <div className="rounded-3xl border border-line bg-gradient-to-br from-panel-2 via-panel to-ink p-8 text-center sm:p-12">
          <Newspaper className="mx-auto h-6 w-6 text-accent" />
          <h2 className="mt-4 text-2xl font-semibold tracking-tight sm:text-3xl">Start with research. Trade only when it&apos;s proven.</h2>
          <p className="mx-auto mt-3 max-w-xl text-muted">Create your account, talk to the AI analyst, and build your edge one tested step at a time.</p>
          <div className="mt-7 flex flex-wrap justify-center gap-3">
            <Link href="/register" className="inline-flex items-center gap-2 rounded-xl bg-accent px-5 py-3 font-medium text-white hover:bg-accent-strong">Create account <ArrowRight className="h-4 w-4" /></Link>
            <Link href="/login" className="rounded-xl border border-line bg-panel px-5 py-3 font-medium hover:border-faint">Log in</Link>
          </div>
        </div>
      </section>

      <footer className="border-t border-line-soft">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-5 py-8 text-xs text-faint sm:flex-row sm:items-center sm:justify-between">
          <Logo size={22} />
          <p className="max-w-2xl sm:text-right">
            MarketMind AI is an AI research and decision-support tool, not a licensed financial adviser. Trading carries real risk of loss.
            No profit or win rate is promised.
          </p>
        </div>
      </footer>
    </div>
  );
}
