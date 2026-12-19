import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, Bot, Construction } from "lucide-react";
import { CURRENT_PHASE, NAV } from "@/lib/nav";

export default async function ModulePage({ params }: { params: Promise<{ module: string }> }) {
  const { module } = await params;
  const item = NAV.find((n) => n.key === module && n.phase > CURRENT_PHASE);
  if (!item) notFound();
  return (
    <div className="mx-auto max-w-2xl px-4 py-10 sm:px-6 lg:py-16">
      <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-accent/30 bg-accent-soft"><item.icon className="h-6 w-6 text-accent" /></div>
      <h1 className="mt-5 text-2xl font-semibold tracking-tight">{item.label}</h1>
      <p className="mt-3 leading-relaxed text-muted">{item.blurb}</p>
      <div className="mt-6 flex items-start gap-3 rounded-xl border border-line bg-panel p-4 text-sm">
        <Construction className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
        <p className="text-muted">Built in <span className="font-medium text-text">Phase {item.phase}</span>. This page has no sample data on purpose — when it opens, everything you see will be real.</p>
      </div>
      <div className="mt-8 flex flex-wrap gap-3">
        <Link href="/app/analyst" className="inline-flex items-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-medium text-white hover:bg-accent-strong"><Bot className="h-4 w-4" />Ask the AI analyst</Link>
        <Link href="/app" className="inline-flex items-center gap-2 rounded-xl border border-line px-4 py-2.5 text-sm hover:border-faint"><ArrowLeft className="h-4 w-4" />Overview</Link>
      </div>
    </div>
  );
}

export const dynamicParams = false;

export function generateStaticParams() {
  return NAV.filter((n) => n.phase > CURRENT_PHASE).map((n) => ({ module: n.key }));
}
