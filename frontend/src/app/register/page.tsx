"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AuthShell, Field, FormError, SubmitButton } from "@/components/AuthShell";
import { api } from "@/lib/api";

export default function RegisterPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState("");

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const password = String(f.get("password"));
    if (password !== String(f.get("confirm"))) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const r = await api<{ status?: string; message?: string }>("/auth/register", {
        method: "POST",
        body: { full_name: f.get("full_name"), email: f.get("email"), password, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone },
      });
      if (r.status === "pending") {
        setWaiting(r.message ?? "Your account waits for the owner's approval.");
        setBusy(false);
        return;
      }
      router.replace("/app");
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  if (waiting) {
    return (
      <AuthShell title="Thanks, you're on the list" subtitle="The owner approves every new account."
        footer={<>Approved already? <Link href="/login" className="font-medium text-accent hover:underline">Log in</Link></>}>
        <p className="rounded-xl border border-up/30 bg-up/10 p-4 text-sm leading-relaxed text-text">{waiting}</p>
      </AuthShell>
    );
  }

  return (
    <AuthShell title="Create your account" subtitle="The owner approves new accounts. Yours starts in safe research-only mode."
      footer={<>Already have an account? <Link href="/login" className="font-medium text-accent hover:underline">Log in</Link></>}>
      <form onSubmit={onSubmit} className="space-y-4">
        <FormError message={error} />
        <Field label="Full name" name="full_name" autoComplete="name" required minLength={2} placeholder="Your name" />
        <Field label="Email" name="email" type="email" autoComplete="email" required placeholder="you@example.com" />
        <Field label="Password" name="password" type="password" autoComplete="new-password" required minLength={10}
          hint="At least 10 characters, with letters and a number." />
        <Field label="Confirm password" name="confirm" type="password" autoComplete="new-password" required />
        <SubmitButton busy={busy}>Create account</SubmitButton>
        <p className="text-center text-xs leading-relaxed text-faint">
          MarketMind AI is a research tool, not a financial adviser. Trading carries risk of loss.
        </p>
      </form>
    </AuthShell>
  );
}
