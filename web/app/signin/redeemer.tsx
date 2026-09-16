"use client";

import { useEffect, useRef, useState } from "react";
import type { RedeemCopy } from "@/lib/config";

export function Redeemer({ token, copy }: { token: string | null; copy: RedeemCopy }) {
  const [message, setMessage] = useState(copy.title);
  // The token is single-use, so a second POST would report the first one's success
  // as an expiry. StrictMode double-invokes effects, so this guard is not optional.
  const redeemed = useRef(false);

  useEffect(() => {
    if (!token) {
      setMessage(copy.expired);
      return;
    }
    if (redeemed.current) return;
    redeemed.current = true;

    fetch("/api/auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token }),
    })
      .then((response) => setMessage(response.ok ? copy.success : copy.expired))
      .catch(() => setMessage(copy.expired));
  }, [token, copy]);

  return <p className="text-lg">{message}</p>;
}
