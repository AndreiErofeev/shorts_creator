"use client";

import { useState } from "react";
import type { SignInCopy } from "@/lib/config";

type State = "asking" | "sending" | "sent";

export function SignInForm({ copy }: { copy: SignInCopy }) {
  const [email, setEmail] = useState("");
  const [state, setState] = useState<State>("asking");
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setState("sending");
    setError(null);

    try {
      const response = await fetch("/api/auth/magic-link", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });

      if (response.status === 202) {
        setState("sent");
        return;
      }
      setState("asking");
      // Only the API's own rejection is about the address; anything else is ours.
      setError(response.status === 422 ? copy.invalid_email : copy.request_failed);
    } catch {
      setState("asking");
      setError(copy.request_failed);
    }
  }

  if (state === "sent") {
    return (
      <div>
        <h1 className="text-2xl font-semibold">{copy.sent_title}</h1>
        <p className="mt-3 text-neutral-600">{copy.sent_notice}</p>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold">{copy.title}</h1>
        <p className="mt-2 text-neutral-600">{copy.subtitle}</p>
      </div>

      <label className="flex flex-col gap-1.5 text-sm font-medium">
        {copy.email_label}
        <input
          type="email"
          required
          value={email}
          placeholder={copy.email_placeholder}
          onChange={(event) => setEmail(event.target.value)}
          className="rounded-lg border border-neutral-300 bg-white px-3 py-2 text-base font-normal outline-none focus:border-neutral-900"
        />
      </label>

      {error && <p className="text-sm text-red-600">{error}</p>}

      <button
        type="submit"
        disabled={state === "sending"}
        className="rounded-lg bg-neutral-900 px-4 py-2.5 font-medium text-white disabled:opacity-50"
      >
        {copy.submit}
      </button>

      <p className="text-sm text-neutral-500">{copy.sent_notice}</p>
    </form>
  );
}
