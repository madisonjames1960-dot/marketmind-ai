export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#151a24" stroke="#2a3244" />
      <path d="M7 21.5 12 14l4.5 5 4-7 4.5 9.5" fill="none" stroke="#8b7cf6" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="25" cy="21.5" r="1.8" fill="#e7e9ef" />
    </svg>
  );
}

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <LogoMark size={size} />
      <span className="text-[15px] font-semibold tracking-tight text-text">
        MarketMind <span className="text-accent">AI</span>
      </span>
    </span>
  );
}
