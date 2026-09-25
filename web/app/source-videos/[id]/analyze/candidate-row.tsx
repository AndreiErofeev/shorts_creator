"use client";

import { useEffect, useRef } from "react";
import type { CaptionStyleTokens, ReviewCopy } from "@/lib/config";
import { CandidatePlayer } from "./candidate-player";
import type { TimedWord } from "./caption-overlay";

export type CandidateState = "proposed" | "kept" | "rejected";

export type Candidate = {
  id: string;
  title: string;
  reason: string;
  tier: string;
  state: CandidateState;
  rank: number;
  start_seconds: number;
  end_seconds: number;
};

/** One Candidate: tier, title, reason, Keep/Skip (pressing the active one undoes it), Play
 * when a preview exists, and the "adjust" disclosure -- collapsed; its controls arrive with
 * KAN-104. Keep and Skip are secondary so the suggestion card holds the one primary action. */
export function CandidateRow({
  candidate,
  words,
  tierLabel,
  copy,
  previewUrl,
  playing,
  onTogglePlay,
  captionTokens,
  disabled,
  onDecide,
  onPreviewError,
  onPreviewPlaying,
  onStopped,
}: {
  candidate: Candidate;
  words: TimedWord[];
  tierLabel: string;
  copy: ReviewCopy;
  previewUrl: string | null;
  playing: boolean;
  onTogglePlay: () => void;
  captionTokens: CaptionStyleTokens | null;
  disabled: boolean;
  onDecide: (state: CandidateState) => void;
  onPreviewError: (url: string) => void;
  onPreviewPlaying: (url: string) => void;
  onStopped: () => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);

  // Another row started playing, or preview was withdrawn: this one stops.
  useEffect(() => {
    if (!playing) videoRef.current?.pause();
  }, [playing]);

  function togglePlay() {
    const video = videoRef.current;
    if (video && !playing) {
      if (video.currentTime >= candidate.end_seconds || video.currentTime < candidate.start_seconds) {
        video.currentTime = candidate.start_seconds;
      }
      // Inside the click, so the browser treats it as user-initiated playback.
      video.play().catch(() => undefined);
    }
    onTogglePlay();
  }

  const kept = candidate.state === "kept";
  const skipped = candidate.state === "rejected";
  const button = "rounded-lg border px-3 py-1.5 text-sm disabled:opacity-50";

  return (
    <li
      className={`rounded-lg border p-3 ${skipped ? "border-neutral-200 opacity-60" : "border-neutral-300"}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">{candidate.title}</span>
        <span className="shrink-0 text-xs uppercase text-neutral-500">{tierLabel}</span>
      </div>
      <p className="mt-1 text-sm text-neutral-600">{candidate.reason}</p>

      {previewUrl && (
        <CandidatePlayer
          videoRef={videoRef}
          url={previewUrl}
          start={candidate.start_seconds}
          end={candidate.end_seconds}
          visible={playing}
          words={words}
          captionTokens={captionTokens}
          onError={onPreviewError}
          onPlaying={onPreviewPlaying}
          onPaused={onStopped}
        />
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        {previewUrl && (
          <button type="button" onClick={togglePlay} className={`${button} border-neutral-300`}>
            {playing ? copy.stop : copy.play}
          </button>
        )}
        <button
          type="button"
          disabled={disabled}
          aria-pressed={kept}
          onClick={() => onDecide(kept ? "proposed" : "kept")}
          className={`${button} ${kept ? "border-neutral-900 font-medium" : "border-neutral-300"}`}
        >
          {kept ? copy.kept : copy.keep}
        </button>
        <button
          type="button"
          disabled={disabled}
          aria-pressed={skipped}
          onClick={() => onDecide(skipped ? "proposed" : "rejected")}
          className={`${button} ${skipped ? "border-neutral-900 font-medium" : "border-neutral-300"}`}
        >
          {skipped ? copy.skipped : copy.skip}
        </button>
      </div>

      <details className="mt-2 text-sm">
        <summary className="cursor-pointer text-neutral-500">{copy.adjust}</summary>
        <p className="mt-1 text-xs text-neutral-500">{copy.adjust_empty}</p>
      </details>
    </li>
  );
}
