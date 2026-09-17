"use client";

import { useEffect, useState } from "react";
import type { AccountCopy } from "@/lib/config";

type Account = {
  balance: number;
  source_video_retention_days: number;
  clip_retention_days: number;
};

type State =
  | { status: "loading" }
  | { status: "ready"; account: Account }
  | { status: "signed_out" }
  | { status: "failed" };

export function AccountView({ copy }: { copy: AccountCopy }) {
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;

    // Same-origin (proxied by next.config.ts), so the session cookie rides
    // along by default — no CORS-style credentials wiring needed.
    fetch("/api/account")
      .then(async (response) => {
        if (cancelled) return;
        if (response.status === 401) {
          setState({ status: "signed_out" });
          return;
        }
        if (!response.ok) {
          setState({ status: "failed" });
          return;
        }
        setState({ status: "ready", account: (await response.json()) as Account });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "failed" });
      });

    return () => {
      cancelled = true;
    };
  }, []);

  if (state.status === "loading") return null;

  if (state.status === "signed_out") {
    return <p className="text-neutral-600">{copy.not_signed_in}</p>;
  }

  if (state.status === "failed") {
    return <p className="text-sm text-red-600">{copy.request_failed}</p>;
  }

  const { account } = state;

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">{copy.title}</h1>

      <div>
        <p className="text-sm font-medium text-neutral-500">{copy.balance_label}</p>
        <p className="text-3xl font-semibold">{account.balance}</p>
      </div>

      <ul className="flex flex-col gap-1 text-neutral-600">
        <li>
          {copy.source_video_retention_label.replace(
            "{days}",
            String(account.source_video_retention_days)
          )}
        </li>
        <li>{copy.clip_retention_label.replace("{days}", String(account.clip_retention_days))}</li>
      </ul>
    </div>
  );
}
