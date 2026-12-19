import Link from "next/link";
import { Check } from "lucide-react";
import { Logo } from "@/components/Logo";

const points = [
  "Weekly outlook across forex, gold, crypto, stocks and more",
  "AI analyst that checks real data before it answers",
  "Independent risk engine with strict loss limits",
  "Research-only mode until you decide otherwise",
];

export function AuthShell({ title, subtitle, children, footer }: { title: string; subtitle: string; children: React.ReactNode; footer: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden border-r border-line-soft bg-panel lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div className="grid-bg pointer-events-none absolute inset-0" />
        <div className="pointer-events-none absolute -left-20 top-1/3 h-80 w-80 rounded-full bg-accent/10 blur-[100px]" />
        <Link href="/" className="relative"><Logo /></Link>
        <div className="relative">
          <h2 className="max-w-md text-3xl font-semibold leading-tight tracking-tight">Your personal market research desk.</h2>
          <ul className="mt-8 space-y-3.5">
            {points.map((p) => (
              <li key={p} className="flex items-start gap-3 text-muted">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accent-soft"><Check className="h-3 w-3 text-accent" /></span>
                {p}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-faint">AI research and decision support. Not financial advice. Trading carries risk of loss.</p>
      </aside>
      <main className="flex flex-col px-5 py-8 sm:px-10">
        <Link href="/" className="lg:hidden"><Logo /></Link>
        <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center py-10">
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          <p className="mt-2 text-sm text-muted">{subtitle}</p>
          <div className="mt-8">{children}</div>
          <div className="mt-6 text-center text-sm text-muted">{footer}</div>
        </div>
      </main>
    </div>
  );
}

export function Field({ label, hint, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium">{label}</span>
      <input
        {...props}
        className="w-full rounded-xl border border-line bg-panel-2 px-3.5 py-2.5 text-[15px] outline-none placeholder:text-faint focus:border-accent focus:ring-2 focus:ring-accent/25"
      />
      {hint && <span className="mt-1.5 block text-xs text-faint">{hint}</span>}
    </label>
  );
}

export function FormError({ message }: { message: string }) {
  if (!message) return null;
  return <p role="alert" className="rounded-xl border border-down/30 bg-down/10 px-3.5 py-2.5 text-sm text-down">{message}</p>;
}

export function SubmitButton({ busy, children }: { busy: boolean; children: React.ReactNode }) {
  return (
    <button type="submit" disabled={busy}
      className="w-full rounded-xl bg-accent px-4 py-3 font-medium text-white transition hover:bg-accent-strong disabled:cursor-wait disabled:opacity-60">
      {busy ? "Please wait…" : children}
    </button>
  );
}
