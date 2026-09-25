"use client";

import { useEffect, useRef, useState } from "react";
import type { CaptionStyleTokens } from "@/lib/config";
import { CaptionOverlay, type TimedWord } from "./caption-overlay";

/** Plays one Candidate in place by seeking the Source Video's single preview proxy over
 * HTTP ranges (ADR 0005): starts at the Candidate's start, stops at its end. The caption
 * overlay is optional and independent of playback. */
export function CandidatePlayer({
  url,
  start,
  end,
  words,
  captionTokens,
}: {
  url: string;
  start: number;
  end: number;
  words: TimedWord[];
  captionTokens: CaptionStyleTokens | null;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [currentTime, setCurrentTime] = useState(start);
  const [height, setHeight] = useState(0);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const observer = new ResizeObserver(() => setHeight(video.clientHeight));
    observer.observe(video);
    return () => observer.disconnect();
  }, []);

  function handleLoaded() {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = start;
    video.play().catch(() => undefined);
  }

  function handleTimeUpdate() {
    const video = videoRef.current;
    if (!video) return;
    if (video.currentTime >= end) {
      video.pause();
      video.currentTime = end;
    }
    setCurrentTime(video.currentTime);
  }

  return (
    <div className="relative mt-2 overflow-hidden rounded-md bg-black">
      <video
        ref={videoRef}
        src={`${url}#t=${start},${end}`}
        controls
        playsInline
        preload="metadata"
        onLoadedMetadata={handleLoaded}
        onTimeUpdate={handleTimeUpdate}
        className="block w-full"
      />
      {captionTokens && (
        <CaptionOverlay
          words={words}
          currentTime={currentTime}
          tokens={captionTokens}
          height={height}
        />
      )}
    </div>
  );
}
