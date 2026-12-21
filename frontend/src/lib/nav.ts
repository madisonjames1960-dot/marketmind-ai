import {
  BookOpen, Bot, BrainCircuit, BriefcaseBusiness, CalendarRange, CandlestickChart, FlaskConical, Globe2, LayoutDashboard, Link2,
  type LucideIcon, NotebookPen, Radio, Settings, ShieldHalf, Users,
} from "lucide-react";

export type NavItem = { key: string; label: string; href: string; icon: LucideIcon; phase: number; blurb: string; ownerOnly?: boolean };

export const NAV: NavItem[] = [
  { key: "overview", label: "Overview", href: "/app", icon: LayoutDashboard, phase: 1, blurb: "Your whole operation at a glance." },
  { key: "intelligence", label: "Intelligence", href: "/app/intelligence", icon: Globe2, phase: 2,
    blurb: "Research every market — forex, commodities, crypto, meme coins, stocks, ETFs and derivatives — with sources. Includes the list of what can be researched vs. what can be traded." },
  { key: "outlook", label: "Weekly Outlook", href: "/app/outlook", icon: CalendarRange, phase: 3,
    blurb: "Every Sunday: 100-point scores for the whole market list, top three opportunities, markets to avoid, events and risks. Refreshed Monday and during the week. Works even for markets you have no account for." },
  { key: "analyst", label: "AI Analyst", href: "/app/analyst", icon: Bot, phase: 1, blurb: "Ask questions. The AI uses real tools to check facts." },
  { key: "connections", label: "Connections", href: "/app/connections", icon: Link2, phase: 6,
    blurb: "Connect MetaTrader 5, Binance, Bybit and OKX, or use a paper account. Keys that can withdraw are refused." },
  { key: "trading", label: "Trading", href: "/app/trading", icon: CandlestickChart, phase: 7,
    blurb: "Trade ideas, approvals, paper trading and your open trades. Every trade passes the safety checks first and has a stop-loss." },
  { key: "portfolio", label: "Portfolio", href: "/app/portfolio", icon: BriefcaseBusiness, phase: 6,
    blurb: "All accounts together or one by one: equity, positions, profit and loss, fees and currency exposure." },
  { key: "mind", label: "Market Mind", href: "/app/mind", icon: BrainCircuit, phase: 7,
    blurb: "Reads what kind of market it is and uses a strategy proven in that kind of market, or says NO TRADE. Every choice is tested on unseen data against simple rivals first." },
  { key: "signals", label: "Signals", href: "/app/signals", icon: Radio, phase: 7,
    blurb: "Trades to place by hand, only from strategies that proved themselves for the market type right now. With your size, the reason, the proof and an honest record." },
  { key: "strategy", label: "Strategy Lab", href: "/app/strategy", icon: FlaskConical, phase: 5,
    blurb: "Test your Academy strategies on past prices with real fees, spreads and slippage. Unseen-data, walk-forward and Monte Carlo checks catch strategies that only look good on paper." },
  { key: "academy", label: "Academy", href: "/app/academy", icon: BookOpen, phase: 4,
    blurb: "Add YouTube links, PDFs, notes and data files. MarketMind writes study notes, pulls out strategies and makes your library searchable — never straight into trading." },
  { key: "risk", label: "Risk Centre", href: "/app/risk", icon: ShieldHalf, phase: 7,
    blurb: "Loss limits, the emergency stop, the safety watcher and the real-money unlock. Plain code, no AI." },
  { key: "journal", label: "Journal", href: "/app/journal", icon: NotebookPen, phase: 7,
    blurb: "Every trade and every rejected idea, with the full reason. Records cannot be edited afterwards." },
  { key: "settings", label: "Settings", href: "/app/settings", icon: Settings, phase: 1, blurb: "Your profile, timezone, currency and AI answer style." },
  { key: "admin", label: "Admin", href: "/app/admin", icon: Users, phase: 1, ownerOnly: true,
    blurb: "Approve or block people, open or close sign-ups, and set what other users may do." },
];

export const CURRENT_PHASE = 7;
