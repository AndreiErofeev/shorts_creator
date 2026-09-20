"use client";

import { useEffect, useState } from "react";
import type { AnalysisCopy, AppConfig } from "@/lib/config";

type QuoteResponse = {
  credits: number;
  preset: string;
  lo_seconds: number;
  hi_seconds: number;
  offerable_candidate_counts: number[];
  note: string | null;
};

type ConfirmResponse = { analysis_id: string; credits_charged: number };

type InsufficientBalanceDetail = {
  balance: number;
  credits_required: number;
  shortfall: number;
  request_credits_cta: string;
};

type State =
  | { status: "loading" }
  | { status: "not_ready" }
  | { status: "quoted"; quote: QuoteResponse; candidateCount: number | null }
  | { status: "confirming"; quote: QuoteResponse; candidateCount: number }
  | { status: "blocked"; detail: InsufficientBalanceDetail }
  | { status: "confirmed"; analysisId: string; creditsCharged: number }
  | { status: "failed" };

function defaultPreset(presets: AppConfig["analysis"]["presets"]): string {
  const named = Object.entries(presets).find(([, preset]) => preset.default);
  return named ? named[0] : Object.keys(presets)[0];
}

function pickCandidateCount(offered: number[], preferred: number): number | null {
  if (offered.length === 0) return null;
  return offered.includes(preferred) ? preferred : offered[0];
}

export function AnalyzeView({
  sourceVideoId,
  copy,
  analysisConfig,
}: {
  sourceVideoId: string;
  copy: AnalysisCopy;
  analysisConfig: AppConfig["analysis"];
}) {
  const [preset, setPreset] = useState(() => defaultPreset(analysisConfig.presets));
  const [state, setState] = useState<State>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    const window_ = analysisConfig.presets[preset];
    setState({ status: "loading" });

    fetch(`/api/source-videos/${sourceVideoId}/analysis/quote`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset,
        lo_seconds: window_.lo_seconds,
        hi_seconds: window_.hi_seconds,
      }),
    })
      .then(async (response) => {
        if (cancelled) return;
        if (response.status === 422) {
          setState({ status: "not_ready" });
          return;
        }
        if (!response.ok) {
          setState({ status: "failed" });
          return;
        }
        const quote = (await response.json()) as QuoteResponse;
        setState({
          status: "quoted",
          quote,
          candidateCount: pickCandidateCount(
            quote.offerable_candidate_counts,
            analysisConfig.default_candidate_count
          ),
        });
      })
      .catch(() => {
        if (!cancelled) setState({ status: "failed" });
      });

    return () => {
      cancelled = true;
    };
  }, [sourceVideoId, preset, analysisConfig]);

  async function confirm() {
    if (state.status !== "quoted" || state.candidateCount === null) return;
    const { quote, candidateCount } = state;
    setState({ status: "confirming", quote, candidateCount });

    try {
      const response = await fetch(`/api/source-videos/${sourceVideoId}/analysis/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preset: quote.preset,
          lo_seconds: quote.lo_seconds,
          hi_seconds: quote.hi_seconds,
          candidate_count: candidateCount,
        }),
      });
      if (response.status === 422) {
        const body = await response.json().catch(() => null);
        const detail = body?.detail;
        if (detail && typeof detail === "object" && "shortfall" in detail) {
          setState({ status: "blocked", detail: detail as InsufficientBalanceDetail });
          return;
        }
        setState({ status: "failed" });
        return;
      }
      if (!response.ok) {
        setState({ status: "failed" });
        return;
      }
      const confirmed = (await response.json()) as ConfirmResponse;
      setState({
        status: "confirmed",
        analysisId: confirmed.analysis_id,
        creditsCharged: confirmed.credits_charged,
      });
    } catch {
      setState({ status: "failed" });
    }
  }

  if (state.status === "loading") return null;

  if (state.status === "not_ready") {
    return <p className="text-neutral-600">{copy.not_ready}</p>;
  }

  if (state.status === "failed") {
    return <p className="text-sm text-red-600">{copy.confirm_failed}</p>;
  }

  if (state.status === "blocked") {
    const { detail } = state;
    return (
      <div className="flex flex-col gap-3">
        <p className="text-neutral-800">
          {copy.insufficient_balance
            .replace("{credits_required}", String(detail.credits_required))
            .replace("{balance}", String(detail.balance))
            .replace("{shortfall}", String(detail.shortfall))}
        </p>
        <a
          href="/account"
          className="rounded-lg bg-neutral-900 px-4 py-2.5 text-center font-medium text-white"
        >
          {detail.request_credits_cta}
        </a>
      </div>
    );
  }

  if (state.status === "confirmed") {
    return (
      <p className="text-lg">
        {copy.confirm.replace("{credits}", String(state.creditsCharged))}
      </p>
    );
  }

  const { quote, candidateCount } = state;
  const isConfirming = state.status === "confirming";

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold">{copy.title}</h1>

      <p className="text-lg">{copy.price_template.replace("{credits}", String(quote.credits))}</p>

      <div className="flex flex-col gap-2">
        <p className="text-sm font-medium text-neutral-500">{copy.preset_label}</p>
        <div className="flex gap-2">
          {Object.entries(analysisConfig.presets).map(([name, window_]) => (
            <button
              key={name}
              type="button"
              disabled={isConfirming}
              onClick={() => setPreset(name)}
              className={`rounded-lg border px-3 py-2 text-sm ${
                name === preset ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300"
              }`}
            >
              <div>{copy.preset_labels[name] ?? name}</div>
              <div className="text-xs opacity-70">
                {copy.range_template
                  .replace("{lo}", String(window_.lo_seconds))
                  .replace("{hi}", String(window_.hi_seconds))}
              </div>
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-col gap-2">
        <p className="text-sm font-medium text-neutral-500">{copy.count_label}</p>
        {quote.offerable_candidate_counts.length === 0 ? (
          <p className="text-sm text-neutral-600">{quote.note ?? copy.too_short_for_any_count}</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {quote.offerable_candidate_counts.map((count) => (
              <button
                key={count}
                type="button"
                disabled={isConfirming}
                onClick={() =>
                  setState({ status: "quoted", quote, candidateCount: count })
                }
                className={`rounded-lg border px-3 py-2 text-sm ${
                  count === candidateCount
                    ? "border-neutral-900 bg-neutral-900 text-white"
                    : "border-neutral-300"
                }`}
              >
                {count}
              </button>
            ))}
          </div>
        )}
      </div>

      <button
        type="button"
        disabled={candidateCount === null || isConfirming}
        onClick={confirm}
        className="rounded-lg bg-neutral-900 px-4 py-2.5 font-medium text-white disabled:opacity-50"
      >
        {copy.confirm.replace("{credits}", String(quote.credits))}
      </button>
    </div>
  );
}
