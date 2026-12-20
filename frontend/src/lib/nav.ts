import {
  Activity, BookOpen, Bot, BriefcaseBusiness, CalendarRange, CandlestickChart, FlaskConical, Globe2, LayoutDashboard, Link2,
  type LucideIcon, NotebookPen, Settings, ShieldHalf,
} from "lucide-react";

export type NavItem = { key: string; label: string; href: string; icon: LucideIcon; phase: number; blurb: string };

export const NAV: NavItem[] = [
  { key: "overview", label: "Overview", href: "/app", icon: LayoutDashboard, phase: 1, blurb: "Your whole operation at a glance." },
  { key: "intelligence", label: "Intelligence", href: "/app/intelligence", icon: Globe2, phase: 2,
    blurb: "Research every market — forex, commodities, crypto, meme coins, stocks, ETFs and derivatives — with sources. Includes the list of what can be researched vs. what can be traded." },
  { key: "outlook", label: "Weekly Outlook", href: "/app/outlook", icon: CalendarRange, phase: 3,
    blurb: "Every Sunday: 100-point scores for the whole market list, top three opportunities, markets to avoid, events and risks. Refreshed Monday and during the week. Works even for markets you have no account for." },
  { key: "analyst", label: "AI Analyst", href: "/app/analyst", icon: Bot, phase: 1, blurb: "Ask questions. The AI uses real tools to check facts." },
  { key: "connections", label: "Connections", href: "/app/connections", icon: Link2, phase: 6,
    blurb: "Connect MetaTrader 5, Binance, Bybit and OKX, or use a paper account. Read-only first. Keys that can withdraw are refused." },
  { key: "trading", label: "Trading", href: "/app/trading", icon: CandlestickChart, phase: 7,
    blurb: "Trade proposals, approvals and paper trading. Every order passes the independent risk engine and carries a stop-loss held at your broker." },
  { key: "portfolio", label: "Portfolio", href: "/app/portfolio", icon: BriefcaseBusiness, phase: 6,
    blurb: "All accounts together or one by one: equity, positions, profit and loss, fees and currency exposure." },
  { key: "strategy", label: "Strategy Lab", href: "/app/strategy", icon: FlaskConical, phase: 5,
    blurb: "Test your Academy strategies on past prices with real fees, spreads and slippage. Unseen-data, walk-forward and Monte Carlo checks catch strategies that only look good on paper." },
  { key: "academy", label: "Academy", href: "/app/academy", icon: BookOpen, phase: 4,
    blurb: "Add YouTube links, PDFs, notes and data files. MarketMind writes study notes, pulls out strategies and makes your library searchable — never straight into trading." },
  { key: "performance", label: "Performance", href: "/app/performance", icon: Activity, phase: 8,
    blurb: "How often weekly picks, AI ideas and strategy signals were right, and whether your strategies still match their tests." },
  { key: "risk", label: "Risk Centre", href: "/app/risk", icon: ShieldHalf, phase: 7,
    blurb: "Loss limits, exposure, drawdown and the emergency stop. Runs without any AI, so it keeps working if the AI is down." },
  { key: "journal", label: "Journal", href: "/app/journal", icon: NotebookPen, phase: 7,
    blurb: "Every trade and every rejected idea, with the full reason. Records cannot be edited afterwards." },
  { key: "settings", label: "Settings", href: "/app/settings", icon: Settings, phase: 1, blurb: "Your profile, timezone, currency and AI answer style." },
];

export const CURRENT_PHASE = 8;
