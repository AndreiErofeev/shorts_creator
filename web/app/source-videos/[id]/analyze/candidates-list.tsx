"use client";

import { useEffect, useState } from "react";
import type { AnalysisCopy } from "@/lib/config";

type Candidate = {
  id: string;
  title: string;
  reason: string;
  tier: string;
  state: string;
  rank: number;
  start_seconds: number;
  end_seconds: number;
};

type Failure = {
  note: string;
  retry_cta: string | null;
  statement: string | null;
};

type CandidatesResponse = {
  state: string;
  failure: Failure | null;
  requested_count: number;
  returned_count: number;
  note: string | null;
  candidates: Candidate[];
};

/** Read-only Candidates list (KAN-94 D6) -- tier label, title, reason, and the "X of N
 * requested" statement when short (server-rendered in `note`, never padded). No review
 * actions; Keep/Skip is a later slice. Polls while the Analysis Job may still be
 * segmenting, the same way LanguagePicker polls for detected language -- either a
 * non-empty candidate list or the Source Video reaching "ready" ends the poll, since
 * zero Candidates is itself a final, valid outcome (D4). */
export function CandidatesList({
  sourceVideoId,
  analysisId,
  copy,
  pollIntervalMs,
  maxPollAttempts,
  onRetried,
}: {
  sourceVideoId: string;
  analysisId: string;
  copy: AnalysisCopy;
  pollIntervalMs: number;
  maxPollAttempts: number;
  onRetried: (analysisId: string) => void;
}) {
  const [data, setData] = useState<CandidatesResponse | null>(null);
  const [settled, setSettled] = useState(false);
  const [pollFailed, setPollFailed] = useState(false);
  const [retryFailed, setRetryFailed] = useState(false);

  // A retry swaps in a new analysisId: start its read from scratch.
  useEffect(() => {
    setData(null);
    setSettled(false);
    setPollFailed(false);
    setRetryFailed(false);
  }, [analysisId]);

  async function retry() {
    setRetryFailed(false);
    try {
      const response = await fetch(
        `/api/source-videos/${sourceVideoId}/analysis/${analysisId}/retry`,
        { method: "POST" }
      );
      if (response.ok) {
        const body = (await response.json()) as { analysis_id: string };
        onRetried(body.analysis_id);
        return;
      }
    } catch {
      // falls through to the error line below
    }
    setRetryFailed(true);
  }

  useEffect(() => {
    if (settled) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    // D13 fix 5: a run of consecutive failures across either fetch (network error, or
    // a non-OK response) -- a single success on the candidates fetch resets it. Once
    // it reaches maxPollAttempts, the loop stops and shows copy.candidates_poll_failed
    // instead of retrying silently forever with nothing rendered.
    let consecutiveFailures = 0;

    async function poll() {
      let failed = false;
      try {
        const response = await fetch(
          `/api/source-videos/${sourceVideoId}/analysis/${analysisId}/candidates`
        );
        if (response.ok) {
          const body = (await response.json()) as CandidatesResponse;
          if (cancelled) return;
          setData(body);
          consecutiveFailures = 0;
          if (body.candidates.length > 0 || body.state === "failed") {
            setSettled(true);
            return;
          }
        } else {
          failed = true;
        }
        if (!failed) {
          const sourceVideoResponse = await fetch(`/api/source-videos/${sourceVideoId}`);
          if (sourceVideoResponse.ok) {
            const read = (await sourceVideoResponse.json()) as { stage: string };
            if (cancelled) return;
            if (read.stage === "ready") {
              setSettled(true);
              return;
            }
          } else {
            failed = true;
          }
        }
      } catch {
        failed = true;
      }
      if (cancelled) return;
      if (failed) {
        consecutiveFailures += 1;
        if (consecutiveFailures >= maxPollAttempts) {
          setPollFailed(true);
          setSettled(true);
          return;
        }
      }
      timer = setTimeout(poll, pollIntervalMs);
    }

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sourceVideoId, analysisId, settled, pollIntervalMs, maxPollAttempts]);

  if (pollFailed) {
    return (
      <div className="mt-8 flex flex-col gap-3">
        <h2 className="text-lg font-semibold">{copy.candidates_title}</h2>
        <p className="text-sm text-red-600">{copy.candidates_poll_failed}</p>
      </div>
    );
  }

  if (data === null) return null;

  return (
    <div className="mt-8 flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{copy.candidates_title}</h2>
      {data.failure && (
        <div className="flex flex-col gap-2">
          <p className="text-sm text-neutral-600">{data.failure.note}</p>
          {data.failure.retry_cta && (
            <button
              type="button"
              onClick={retry}
              className="self-start rounded-lg bg-black px-4 py-2 text-sm text-white"
            >
              {data.failure.retry_cta}
            </button>
          )}
          {data.failure.statement && (
            <p className="text-sm text-neutral-600">{data.failure.statement}</p>
          )}
          {retryFailed && <p className="text-sm text-red-600">{copy.retry_failed}</p>}
        </div>
      )}
      {!data.failure && data.note && <p className="text-sm text-neutral-600">{data.note}</p>}
      {!data.failure && settled && data.candidates.length === 0 && (
        <p className="text-sm text-neutral-600">{copy.candidates_empty}</p>
      )}
      {data.candidates.length > 0 && (
        <ul className="flex flex-col gap-3">
          {data.candidates.map((candidate) => (
            <li key={candidate.id} className="rounded-lg border border-neutral-300 p-3">
              <div className="flex items-center justify-between gap-2">
                <span className="font-medium">{candidate.title}</span>
                <span className="shrink-0 text-xs uppercase text-neutral-500">
                  {copy.tier_labels[candidate.tier] ?? candidate.tier}
                </span>
              </div>
              <p className="mt-1 text-sm text-neutral-600">{candidate.reason}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
