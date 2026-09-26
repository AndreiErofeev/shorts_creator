"use client";

import { useEffect, useRef, useState } from "react";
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

type RerunWindow = { preset: string; lo_seconds: number; hi_seconds: number };

type Rerun = {
  limit: number;
  used: number;
  remaining: number;
  in_flight: boolean;
  available: boolean;
  last_failed: boolean;
  window: RerunWindow;
};

type CandidatesResponse = {
  state: string;
  preset: string;
  failure: Failure | null;
  requested_count: number;
  returned_count: number;
  note: string | null;
  suggestion: Suggestion | null;
  preview: Preview;
  rerun: Rerun;
  candidates: (Candidate & { words: TimedWord[] })[];
};

/** The review screen (KAN-98): tier, title and reason per Candidate -- never the score --
 * with Keep/Skip, in-place playback off the one preview proxy, a Caption Style preview
 * toggle, and a collapsed per-row "adjust" disclosure. Leads with one suggested action
 * while every Candidate is still proposed (the server's `suggestion`). States "X of N requested" when short (server `note`). Polls
 * until the Analysis leaves `confirmed` (the proxy lands just before it settles) and no
 * Segmentation Re-run is in flight (KAN-105). */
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
  // Decisions saved in this session win over any poll that resolves after them.
  const [overrides, setOverrides] = useState<Record<string, CandidateState>>({});
  const [previewBroken, setPreviewBroken] = useState(false);
  const [rerunPreset, setRerunPreset] = useState<string | null>(null);
  // The line shown under the re-run button when a request did not start one.
  const [rerunError, setRerunError] = useState<string | null>(null);
  const [rerunStarting, setRerunStarting] = useState(false);
  const refreshedUrl = useRef<string | null>(null);
  // Bumped per saved decision, so a read that started before it cannot restore a stale
  // suggestion.
  const decisionVersion = useRef(0);

  // A retry swaps in a new analysisId: start its read from scratch.
  useEffect(() => {
    setData(null);
    setSettled(false);
    setPollFailed(false);
    setRetryFailed(false);
    setPlayingId(null);
    setUpdateFailed(false);
    setOverrides({});
    setPreviewBroken(false);
    setRerunPreset(null);
    setRerunError(null);
    refreshedUrl.current = null;
  }, [analysisId]);

  async function readCandidates(): Promise<CandidatesResponse | null> {
    const response = await fetch(
      `/api/source-videos/${sourceVideoId}/analysis/${analysisId}/candidates`
    );
    return response.ok ? ((await response.json()) as CandidatesResponse) : null;
  }

  // A proxy URL that stops playing (usually an expired signature) is re-signed once by
  // re-reading the list; if the fresh URL fails too, preview is stated unavailable.
  async function handlePreviewError(failedUrl: string) {
    if (failedUrl === refreshedUrl.current) {
      setPreviewBroken(true);
      return;
    }
    try {
      const body = await readCandidates();
      const url = body?.preview.status === "ready" ? body.preview.url : null;
      if (body && url && url !== failedUrl) {
        refreshedUrl.current = url;
        setData((current) => current && { ...current, preview: body.preview });
        return;
      }
    } catch {
      // falls through
    }
    setPreviewBroken(true);
  }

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
    setOverrides((current) => ({ ...current, ...Object.fromEntries(saved) }));
    // The suggestion is the server's: a Keep or Skip ends it at once (as the server
    // does), and a re-read brings it back if an undo returned everything to proposed.
    const version = ++decisionVersion.current;
    if (state !== "proposed") setData((current) => current && { ...current, suggestion: null });
    try {
      const body = await readCandidates();
      if (body && version === decisionVersion.current) {
        setData((current) => current && { ...current, suggestion: body.suggestion });
      }
    } catch {
      // the next decision or reload re-reads it
    }
  }

  // Once a re-signed URL has actually played, a later expiry may re-sign again.
  function handlePreviewPlaying(url: string) {
    if (url === refreshedUrl.current) refreshedUrl.current = null;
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

  // KAN-105: a free Segmentation Re-run in the chosen length window. Kept and skipped
  // Candidates stay; polling resumes until the Re-run settles.
  async function rerun(preset: string) {
    const window_ = presets[preset];
    if (!window_) return;
    setRerunError(null);
    setRerunStarting(true);
    try {
      const response = await fetch(
        `/api/source-videos/${sourceVideoId}/analysis/${analysisId}/reruns`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            preset,
            lo_seconds: window_.lo_seconds,
            hi_seconds: window_.hi_seconds,
          }),
        }
      );
      if (response.ok) {
        setData(
          (current) =>
            current && {
              ...current,
              rerun: { ...current.rerun, in_flight: true, available: false },
            }
        );
        setSettled(false);
        return;
      }
      if (response.status === 409) {
        // The server's state moved on (allowance spent, Analysis not finished): say what
        // it said and re-read, so the button and counts follow the server.
        const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
        setRerunError(
          typeof body?.detail === "string" ? body.detail : reviewCopy.rerun_request_failed
        );
        setSettled(false);
        return;
      }
    } catch {
      // falls through to the error line below
    } finally {
      setRerunStarting(false);
    }
    setRerunError(reviewCopy.rerun_request_failed);
  }

  useEffect(() => {
    if (settled) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    // D13 fix 5: a run of consecutive failed reads (network error, or a non-OK
    // response) -- a single success resets it. Once
    // it reaches maxPollAttempts, the loop stops and shows copy.candidates_poll_failed
    // instead of retrying silently forever with nothing rendered.
    let consecutiveFailures = 0;

    async function poll() {
      let failed = false;
      try {
        const version = decisionVersion.current;
        const body = await readCandidates();
        if (body) {
          if (cancelled) return;
          // Keep a URL the player already holds: swapping src would restart playback.
          // Keep the suggestion if a decision was saved while this read was in flight.
          setData((current) => {
            const next =
              current?.preview.status === "ready" && body.preview.status === "ready"
                ? { ...body, preview: current.preview }
                : body;
            return current && version !== decisionVersion.current
              ? { ...next, suggestion: current.suggestion }
              : next;
          });
          consecutiveFailures = 0;
          if (body.state !== "confirmed" && !body.rerun.in_flight) {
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

  const suggestion = data.suggestion;
  const candidates = data.candidates.map((c) =>
    c.id in overrides ? { ...c, state: overrides[c.id] } : c
  );
  const previewUrl =
    !previewBroken && data.preview.status === "ready" ? data.preview.url : null;
  const previewNote = previewBroken ? reviewCopy.preview_unavailable : data.preview.note;
  const selectedPreset = rerunPreset ?? data.rerun.window.preset;
  const rerunNote = data.rerun.in_flight
    ? reviewCopy.rerun_running
    : data.rerun.remaining === 0
      ? reviewCopy.rerun_spent
      : !data.rerun.available
        ? reviewCopy.rerun_not_available
        : `${reviewCopy.rerun_placeholder} ${reviewCopy.rerun_remaining_template
            .replace("{remaining}", String(data.rerun.remaining))
            .replace("{limit}", String(data.rerun.limit))}`;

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
      {suggestion && (
        <div className="flex flex-col gap-2 rounded-lg border border-neutral-900 p-4">
          <p className="font-medium">{reviewCopy.suggestion_title}</p>
          <p className="text-sm text-neutral-600">
            {reviewCopy.suggestion_body.replace("{count}", String(suggestion.count))}
          </p>
          <button
            type="button"
            disabled={saving}
            onClick={() => setState(suggestion.candidate_ids, "kept")}
            className="self-start rounded-lg bg-neutral-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {reviewCopy.suggestion_cta.replace("{count}", String(suggestion.count))}
          </button>
        </div>
      )}
      {data.candidates.length > 0 && (
        <>
          {/* KAN-105: the length selector and the free re-run, beside the list. */}
          <div className="flex flex-col gap-2 rounded-lg border border-neutral-300 p-3">
            <p className="text-sm font-medium">{reviewCopy.length_label}</p>
            <div className="flex flex-wrap gap-2">
              {Object.entries(presets).map(([name, window_]) => (
                <button
                  key={name}
                  type="button"
                  disabled={!data.rerun.available}
                  onClick={() => setRerunPreset(name)}
                  className={`rounded-lg border px-3 py-1.5 text-xs disabled:opacity-50 ${
                    name === selectedPreset ? "border-neutral-900" : "border-neutral-300"
                  }`}
                >
                  {copy.preset_labels[name] ?? name}{" "}
                  {copy.range_template
                    .replace("{lo}", String(window_.lo_seconds))
                    .replace("{hi}", String(window_.hi_seconds))}
                </button>
              ))}
            </div>
            <button
              type="button"
              disabled={!data.rerun.available || rerunStarting}
              onClick={() => rerun(selectedPreset)}
              className="self-start rounded-lg bg-neutral-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              {reviewCopy.rerun_cta}
            </button>
            <p className="text-xs text-neutral-500">{rerunNote}</p>
            {data.rerun.last_failed && !data.rerun.in_flight && (
              <p className="text-xs text-neutral-500">{reviewCopy.rerun_last_failed}</p>
            )}
            {rerunError && <p className="text-xs text-red-600">{rerunError}</p>}
          </div>
          {previewNote && <p className="text-sm text-neutral-600">{previewNote}</p>}
          {previewUrl && (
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
            {candidates.map((candidate) => (
              <CandidateRow
                key={candidate.id}
                candidate={candidate}
                words={candidate.words}
                tierLabel={copy.tier_labels[candidate.tier] ?? candidate.tier}
                copy={reviewCopy}
                previewUrl={previewUrl}
                playing={playingId === candidate.id}
                onTogglePlay={() =>
                  setPlayingId((current) => (current === candidate.id ? null : candidate.id))
                }
                captionTokens={captionsOn ? captionStyles[captionStyle] ?? null : null}
                disabled={saving}
                onDecide={(state) => setState([candidate.id], state)}
                onPreviewError={handlePreviewError}
                onPreviewPlaying={handlePreviewPlaying}
                onStopped={() =>
                  setPlayingId((current) => (current === candidate.id ? null : current))
                }
              />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
