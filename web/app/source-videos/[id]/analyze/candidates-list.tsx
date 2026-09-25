"use client";

import { useEffect, useState } from "react";
import type { AnalysisCopy, AppConfig, ReviewCopy } from "@/lib/config";
import type { TimedWord } from "./caption-overlay";
import { CandidateRow, type Candidate, type CandidateState } from "./candidate-row";

type Failure = {
  note: string;
  retry_cta: string | null;
  statement: string | null;
};

type Suggestion = { count: number; candidate_ids: string[] };

type Preview = { status: "ready" | "pending" | "unavailable"; url: string | null; note: string | null };

type CandidatesResponse = {
  state: string;
  preset: string;
  failure: Failure | null;
  requested_count: number;
  returned_count: number;
  note: string | null;
  suggestion: Suggestion | null;
  preview: Preview;
  candidates: (Candidate & { words: TimedWord[] })[];
};

/** The review screen (KAN-98): tier, title and reason per Candidate -- never the score --
 * with Keep/Skip, in-place playback off the one preview proxy, a Caption Style preview
 * toggle, and a collapsed per-row "adjust" disclosure. Leads with one suggested action
 * while nothing is decided. States "X of N requested" when short (server `note`). Polls
 * until the Analysis leaves `confirmed`, since the proxy lands just before it settles. */
export function CandidatesList({
  sourceVideoId,
  analysisId,
  copy,
  reviewCopy,
  captionStyles,
  presets,
  pollIntervalMs,
  maxPollAttempts,
  onRetried,
}: {
  sourceVideoId: string;
  analysisId: string;
  copy: AnalysisCopy;
  reviewCopy: ReviewCopy;
  captionStyles: AppConfig["caption_styles"];
  presets: AppConfig["analysis"]["presets"];
  pollIntervalMs: number;
  maxPollAttempts: number;
  onRetried: (analysisId: string) => void;
}) {
  const [data, setData] = useState<CandidatesResponse | null>(null);
  const [settled, setSettled] = useState(false);
  const [pollFailed, setPollFailed] = useState(false);
  const [retryFailed, setRetryFailed] = useState(false);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [captionsOn, setCaptionsOn] = useState(false);
  const [captionStyle, setCaptionStyle] = useState(() => Object.keys(captionStyles)[0] ?? "");
  const [updateFailed, setUpdateFailed] = useState(false);
  const [saving, setSaving] = useState(false);

  // A retry swaps in a new analysisId: start its read from scratch.
  useEffect(() => {
    setData(null);
    setSettled(false);
    setPollFailed(false);
    setRetryFailed(false);
    setPlayingId(null);
    setUpdateFailed(false);
  }, [analysisId]);

  async function setState(candidateIds: string[], state: CandidateState) {
    setSaving(true);
    setUpdateFailed(false);
    const results = await Promise.all(
      candidateIds.map(async (candidateId) => {
        try {
          const response = await fetch(
            `/api/source-videos/${sourceVideoId}/analysis/${analysisId}/candidates/${candidateId}`,
            {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ state }),
            }
          );
          return response.ok ? ((await response.json()) as Candidate) : null;
        } catch {
          return null;
        }
      })
    );
    setSaving(false);
    const saved = new Map(
      results.filter((c): c is Candidate => c !== null).map((c) => [c.id, c.state])
    );
    if (saved.size < candidateIds.length) setUpdateFailed(true);
    if (saved.size === 0) return;
    // Mirrors the server: the first decision ends the guided suggestion.
    setData((current) =>
      current && {
        ...current,
        suggestion: null,
        candidates: current.candidates.map((c) =>
          saved.has(c.id) ? { ...c, state: saved.get(c.id)! } : c
        ),
      }
    );
  }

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
          if (body.state !== "confirmed") {
            setSettled(true);
            return;
          }
        } else {
          failed = true;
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
      {data.suggestion && (
        <div className="flex flex-col gap-2 rounded-lg border border-neutral-900 p-4">
          <p className="font-medium">{reviewCopy.suggestion_title}</p>
          <p className="text-sm text-neutral-600">
            {reviewCopy.suggestion_body.replace("{count}", String(data.suggestion.count))}
          </p>
          <button
            type="button"
            disabled={saving}
            onClick={() => setState(data.suggestion!.candidate_ids, "kept")}
            className="self-start rounded-lg bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {reviewCopy.suggestion_cta.replace("{count}", String(data.suggestion.count))}
          </button>
        </div>
      )}
      {data.candidates.length > 0 && (
        <>
          {/* KAN-105 builds the free Segmentation Re-run; this slot shows where it lives,
              disabled, with its placeholder copy. */}
          <div className="flex flex-col gap-2 rounded-lg border border-dashed border-neutral-300 p-3">
            <p className="text-sm font-medium text-neutral-500">{reviewCopy.length_label}</p>
            <div className="flex flex-wrap gap-2">
              {Object.entries(presets).map(([name, window_]) => (
                <span
                  key={name}
                  className={`rounded-lg border px-3 py-1.5 text-xs ${
                    name === data.preset ? "border-neutral-900" : "border-neutral-300 text-neutral-400"
                  }`}
                >
                  {copy.preset_labels[name] ?? name}{" "}
                  {copy.range_template
                    .replace("{lo}", String(window_.lo_seconds))
                    .replace("{hi}", String(window_.hi_seconds))}
                </span>
              ))}
            </div>
            <button
              type="button"
              disabled
              className="self-start rounded-lg border border-neutral-300 px-3 py-1.5 text-xs text-neutral-400"
            >
              {reviewCopy.rerun_cta}
            </button>
            <p className="text-xs text-neutral-500">{reviewCopy.rerun_placeholder}</p>
          </div>
          {data.preview.note && <p className="text-sm text-neutral-600">{data.preview.note}</p>}
          {data.preview.status === "ready" && (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={captionsOn}
                  onChange={(event) => setCaptionsOn(event.target.checked)}
                />
                {reviewCopy.caption_preview_toggle}
              </label>
              {captionsOn && (
                <label className="flex items-center gap-2">
                  <span className="text-neutral-500">{reviewCopy.caption_style_label}</span>
                  <select
                    value={captionStyle}
                    onChange={(event) => setCaptionStyle(event.target.value)}
                    className="rounded-lg border border-neutral-300 px-2 py-1"
                  >
                    {Object.keys(captionStyles).map((name) => (
                      <option key={name} value={name}>
                        {reviewCopy.caption_style_labels[name] ?? name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          )}
          {updateFailed && <p className="text-sm text-red-600">{reviewCopy.update_failed}</p>}
          <ul className="flex flex-col gap-3">
            {data.candidates.map((candidate) => (
              <CandidateRow
                key={candidate.id}
                candidate={candidate}
                words={candidate.words}
                tierLabel={copy.tier_labels[candidate.tier] ?? candidate.tier}
                copy={reviewCopy}
                previewUrl={data.preview.status === "ready" ? data.preview.url : null}
                playing={playingId === candidate.id}
                onTogglePlay={() =>
                  setPlayingId((current) => (current === candidate.id ? null : candidate.id))
                }
                captionTokens={captionsOn ? captionStyles[captionStyle] ?? null : null}
                disabled={saving}
                onDecide={(state) => setState([candidate.id], state)}
              />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
