"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, ArrowUp, Bot, History, Plus, Trash2, Wrench, X } from "lucide-react";
import { Markdown } from "@/components/Markdown";
import { IdeaCard } from "@/components/trading/IdeaCard";
import { api, ApiError, type Conversation, type Message } from "@/lib/api";

const TOOL_LABELS: Record<string, string> = {
  get_platform_status: "Platform status", get_my_settings: "Your settings", get_portfolio: "Portfolio", get_trade_records: "Trade history", sync_my_accounts: "Refreshed accounts",
  search_my_chats: "Past chats", get_crypto_price: "Live crypto price", web_search: "Web search",
  list_markets: "Market list", get_market_quote: "Live price", get_price_measurements: "Price measurements",
  compare_markets: "Market comparison", check_meme_token: "Meme coin safety check", search_news: "News",
  get_social_discussions: "Social discussions", get_weekly_outlook: "Weekly outlook", get_market_score: "Market score",
  get_economic_calendar: "Economic calendar",
  search_knowledge_base: "Your Academy library", list_academy_sources: "Academy sources", get_strategy_spec: "Strategy form",
  calculate_position_size: "Position-size calculator", update_my_preferences: "Updated preferences",
  list_backtests: "Strategy Lab tests", get_backtest_result: "Strategy Lab result", get_market_mind: "Market Mind",
  get_trading_status: "Trading status", get_trade_journal: "Journal", propose_trade: "Trade idea", find_trade_now: "Find a trade now",
};

const SUGGESTIONS = [
  "I want to trade today. Find me a trade I can approve.",
  "How do I place a trade in MarketMind? Teach me step by step.",
  "Explain what a stop-loss is and why it matters.",
  "Which market should I focus on this week?",
];

type AiStatus = { connected: boolean; provider: string | null; tools: { name: string }[] };

// The answer as it is being written (from /ai/chat/stream).
type Live = { agentName: string | null; tools: string[]; text: string };
type StreamEvent =
  | { type: "agent"; agent_name: string }
  | { type: "tool"; name: string }
  | { type: "text"; delta: string }
  | { type: "ping" }
  | { type: "done"; conversation: Conversation; reply: Message }
  | { type: "error"; message: string };

/** Sends a question and calls onEvent for each line the server sends back while the answer is written. */
async function streamChat(body: { message: string; conversation_id: string | null }, onEvent: (e: StreamEvent) => void) {
  let res: Response;
  try {
    res = await fetch("/api/ai/chat/stream", {
      method: "POST",
      credentials: "same-origin",
      headers: { "content-type": "application/json", "x-mm-client": "web" },
      body: JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your internet connection and try again.");
  }
  if (!res.ok || !res.body) {
    let detail: string | undefined;
    try { detail = (await res.json())?.detail; } catch { /* empty body */ }
    throw new ApiError(res.status, typeof detail === "string" ? detail : "Something went wrong. Please try again.");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    let nl: number;
    while ((nl = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, nl).trim();
      buffer = buffer.slice(nl + 1);
      if (line) onEvent(JSON.parse(line) as StreamEvent);
    }
    if (done) break;
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer) as StreamEvent);
}

function AnalystInner() {
  const params = useSearchParams();
  const router = useRouter();
  const [convs, setConvs] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const [live, setLive] = useState<Live | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const sentInitial = useRef(false);

  const loadConvs = useCallback(() => api<Conversation[]>("/ai/conversations").then(setConvs).catch(() => {}), []);

  useEffect(() => {
    loadConvs();
    api<AiStatus>("/ai/status").then(setStatus).catch(() => {});
  }, [loadConvs]);

  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [messages, busy, live?.tools.length]);
  // While words arrive, keep the newest ones in view without the smooth-scroll jitter.
  useEffect(() => { if (live?.text) endRef.current?.scrollIntoView({ block: "end" }); }, [live?.text]);

  async function open(id: string) {
    setShowHistory(false);
    setError("");
    try {
      const c = await api<{ messages: Message[] }>(`/ai/conversations/${id}`);
      setActiveId(id);
      setMessages(c.messages);
    } catch (e) { setError((e as Error).message); }
  }

  function newChat() { setActiveId(null); setMessages([]); setError(""); setShowHistory(false); }

  async function remove(id: string) {
    if (!confirm("Delete this chat? This can't be undone.")) return;
    try {
      await api(`/ai/conversations/${id}`, { method: "DELETE" });
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    if (id === activeId) newChat();
    loadConvs();
  }

  const send = useCallback(async (text: string) => {
    const msg = text.trim();
    if (!msg || busy) return;
    setBusy(true);
    setError("");
    setInput("");
    const temp: Message = { id: `tmp-${Date.now()}`, role: "user", content: msg, agent_code: null, agent_name: null, is_setup_mode: false, tool_calls: [], created_at: new Date().toISOString() };
    setMessages((m) => [...m, temp]);
    setLive({ agentName: null, tools: [], text: "" });
    let finished = false;
    try {
      await streamChat({ message: msg, conversation_id: activeId }, (e) => {
        if (e.type === "agent") setLive((l) => l && { ...l, agentName: e.agent_name });
        else if (e.type === "tool") setLive((l) => l && { ...l, tools: [...l.tools, e.name] });
        else if (e.type === "text") setLive((l) => l && { ...l, text: l.text + e.delta });
        else if (e.type === "done") {
          finished = true;
          setActiveId(e.conversation.id);
          setMessages((m) => [...m, e.reply]);
          setLive(null);
          loadConvs();
        } else if (e.type === "error") {
          finished = true;
          setError(e.message);
        }
      });
      if (!finished) setError("The answer was cut off. Please ask again.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLive(null);
      setBusy(false);
    }
  }, [activeId, busy, loadConvs]);

  useEffect(() => {
    const q = params.get("q");
    if (q && !sentInitial.current) {
      sentInitial.current = true;
      router.replace("/app/analyst");
      send(q);
    }
  }, [params, router, send]);

  const history = (
    <div className="flex h-full flex-col">
      <button onClick={newChat} className="m-3 flex items-center justify-center gap-2 rounded-xl border border-line bg-panel-2 py-2.5 text-sm hover:border-faint">
        <Plus className="h-4 w-4" /> New conversation
      </button>
      <div className="flex-1 space-y-0.5 overflow-y-auto px-2 pb-3">
        {convs.length === 0 && <p className="px-3 py-2 text-xs text-faint">No conversations yet.</p>}
        {convs.map((c) => (
          <div key={c.id} className={`group flex items-center rounded-lg ${c.id === activeId ? "bg-accent-soft" : "hover:bg-panel-2"}`}>
            <button onClick={() => open(c.id)} className="min-w-0 flex-1 truncate px-3 py-2 text-left text-sm text-muted">{c.title}</button>
            <button onClick={() => remove(c.id)} aria-label="Delete conversation" title="Delete conversation" className="p-2.5 text-faint hover:text-down lg:opacity-60 lg:group-hover:opacity-100"><Trash2 className="h-4 w-4 lg:h-3.5 lg:w-3.5" /></button>
          </div>
        ))}
      </div>
    </div>
  );

  return (
    <div className="flex h-[calc(100dvh-3.5rem-4.5rem)] lg:h-dvh">
      <aside className="hidden w-64 shrink-0 border-r border-line-soft lg:block">{history}</aside>

      {showHistory && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/60" onClick={() => setShowHistory(false)} />
          <div className="absolute inset-y-0 left-0 w-[82%] max-w-xs border-r border-line bg-panel">
            <div className="flex items-center justify-between border-b border-line-soft px-4 py-3">
              <p className="font-medium">Conversations</p>
              <button onClick={() => setShowHistory(false)} aria-label="Close"><X className="h-5 w-5 text-muted" /></button>
            </div>
            {history}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center justify-between gap-3 border-b border-line-soft px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2">
            <button onClick={() => setShowHistory(true)} aria-label="Conversations" className="rounded-lg p-1.5 text-muted hover:bg-panel-2 lg:hidden"><History className="h-5 w-5" /></button>
            <h1 className="font-medium">AI Analyst</h1>
          </div>
          <div className="flex items-center gap-2">
          {activeId && !busy && (
            <button onClick={() => remove(activeId)} aria-label="Delete this chat" title="Delete this chat"
              className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2.5 py-1.5 text-xs text-muted hover:border-down/40 hover:text-down">
              <Trash2 className="h-3.5 w-3.5" /><span className="hidden sm:inline">Delete chat</span>
            </button>
          )}
          {status && (status.connected
            ? <span className="rounded-full border border-up/30 bg-up/10 px-2.5 py-1 text-[11px] text-up">AI connected · {status.tools.length} tools</span>
            : <span className="rounded-full border border-warn/30 bg-warn/10 px-2.5 py-1 text-[11px] text-warn">Setup mode · AI key needed</span>)}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl px-4 py-6 sm:px-6">
            {messages.length === 0 && !busy && (
              <div className="fade-up pt-6 text-center sm:pt-12">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><Bot className="h-6 w-6 text-accent" /></div>
                <h2 className="mt-4 text-xl font-semibold">Ask anything</h2>
                <p className="mx-auto mt-2 max-w-md text-sm text-muted">Markets, trading basics or how to use MarketMind — it teaches step by step in simple words. For prices and your account it checks real data, and says so when data isn&apos;t available.</p>
                <div className="mt-8 grid gap-2 text-left sm:grid-cols-2">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} onClick={() => send(s)} className="rounded-xl border border-line bg-panel p-3.5 text-sm text-muted transition hover:border-faint hover:text-text">{s}</button>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-6">
              {messages.map((m) => m.role === "user" ? (
                <div key={m.id} className="flex justify-end">
                  <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-accent/90 px-4 py-2.5 text-[15px] text-white">{m.content}</div>
                </div>
              ) : (
                <div key={m.id} className="flex gap-3">
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-panel-2"><Bot className="h-4 w-4 text-accent" /></div>
                  <div className="min-w-0 flex-1">
                    <p className="mb-1.5 text-xs text-faint">{m.agent_name ?? "MarketMind"}</p>
                    {m.tool_calls?.length > 0 && (
                      <div className="mb-2.5 flex flex-wrap gap-1.5">
                        {m.tool_calls.map((t, i) => (
                          <span key={i} title={JSON.stringify(t.args)}
                            className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] ${t.ok ? "border-line bg-panel-2 text-muted" : "border-warn/30 bg-warn/10 text-warn"}`}>
                            <Wrench className="h-3 w-3" />{TOOL_LABELS[t.name] ?? t.name}{!t.ok && " · no data"}
                          </span>
                        ))}
                      </div>
                    )}
                    <div className={`text-[15px] leading-relaxed ${m.is_setup_mode ? "rounded-xl border border-warn/25 bg-warn/5 p-4" : ""}`}><Markdown text={m.content} /></div>
                    {[...new Set((m.tool_calls ?? []).map((t) => t.proposal_id).filter((x): x is string => !!x))].map((pid) => <IdeaCard key={pid} id={pid} />)}
                  </div>
                </div>
              ))}
              {busy && (
                <div className="flex gap-3">
                  <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-panel-2"><Bot className={`h-4 w-4 text-accent ${live?.text ? "" : "animate-pulse"}`} /></div>
                  <div className="min-w-0 flex-1">
                    {live?.agentName && <p className="mb-1.5 text-xs text-faint">{live.agentName}</p>}
                    {live && live.tools.length > 0 && (
                      <div className="mb-2.5 flex flex-wrap gap-1.5">
                        {live.tools.map((t, i) => (
                          <span key={i} className="inline-flex items-center gap-1 rounded-md border border-line bg-panel-2 px-2 py-0.5 text-[11px] text-muted">
                            <Wrench className="h-3 w-3" />{TOOL_LABELS[t] ?? t}
                          </span>
                        ))}
                      </div>
                    )}
                    {live?.text
                      ? <div className="text-[15px] leading-relaxed"><Markdown text={live.text} /></div>
                      : <p className="pt-1.5 text-sm text-muted">{live && live.tools.length > 0 ? "Checking data…" : "Thinking…"}</p>}
                  </div>
                </div>
              )}
              {error && (
                <div className="flex items-start gap-2 rounded-xl border border-down/30 bg-down/10 p-3 text-sm text-down">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
                </div>
              )}
            </div>
            <div ref={endRef} />
          </div>
        </div>

        <form onSubmit={(e) => { e.preventDefault(); send(input); }} className="border-t border-line-soft bg-ink px-4 py-3 sm:px-6">
          <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-2xl border border-line bg-panel p-2 pl-4 focus-within:border-accent">
            <textarea value={input} onChange={(e) => setInput(e.target.value)} rows={1} maxLength={8000}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !("ontouchstart" in window)) { e.preventDefault(); send(input); } }}
              placeholder="Ask anything: markets, trading basics, how to use the app…"
              className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent py-2 text-[15px] outline-none placeholder:text-faint" />
            <button disabled={busy || !input.trim()} aria-label="Send" className="rounded-xl bg-accent p-2.5 text-white hover:bg-accent-strong disabled:opacity-40"><ArrowUp className="h-4 w-4" /></button>
          </div>
          <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-faint">AI research assistant — not financial advice. The chat can never place a trade.</p>
        </form>
      </div>
    </div>
  );
}

export default function AnalystPage() {
  return <Suspense><AnalystInner /></Suspense>;
}
