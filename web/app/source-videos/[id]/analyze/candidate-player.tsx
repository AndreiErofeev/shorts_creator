"use client";

import { useEffect, useRef, useState, type RefObject } from "react";
import type { CaptionStyleTokens } from "@/lib/config";
import { CaptionOverlay, type TimedWord } from "./caption-overlay";

/** Plays one Candidate in place by seeking the Source Video's single preview proxy over
 * HTTP ranges (ADR 0005). The row owns `videoRef` so its Play click can call play() inside
 * the user gesture; this element stays mounted (preload none, hidden) until then. While
 * playing, a requestAnimationFrame loop stops at the Candidate's end and drives the
 * caption overlay, which is optional and independent of playback. */
export function CandidatePlayer({
  videoRef,
  url,
  start,
  end,
  visible,
  words,
  captionTokens,
  onError,
  onPlaying,
  onPaused,
}: {
  videoRef: RefObject<HTMLVideoElement | null>;
  url: string;
  start: number;
  end: number;
  visible: boolean;
  words: TimedWord[];
  captionTokens: CaptionStyleTokens | null;
  onError: (url: string) => void;
  onPlaying: (url: string) => void;
  onPaused: () => void;
}) {
  const [currentTime, setCurrentTime] = useState(start);
  const [height, setHeight] = useState(0);
  const frame = useRef<number | null>(null);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const observer = new ResizeObserver(() => setHeight(video.clientHeight));
    observer.observe(video);
    return () => {
      observer.disconnect();
      if (frame.current !== null) cancelAnimationFrame(frame.current);
    };
  }, [videoRef]);

  function tick() {
    const video = videoRef.current;
    frame.current = null;
    if (!video) return;
    if (video.currentTime >= end) {
      video.pause();
      video.currentTime = end;
    }
    setCurrentTime(video.currentTime);
    if (!video.paused) frame.current = requestAnimationFrame(tick);
  }

  function handlePlay() {
    const video = videoRef.current;
    if (!video) return;
    if (video.currentTime >= end || video.currentTime < start) video.currentTime = start;
    if (frame.current === null) frame.current = requestAnimationFrame(tick);
  }

  return (
    <div className={`relative mt-2 overflow-hidden rounded-md bg-black ${visible ? "" : "hidden"}`}>
      <video
        ref={videoRef}
        src={`${url}#t=${start},${end}`}
        controls
        playsInline
        preload="none"
        onPlay={handlePlay}
        onSeeked={() => setCurrentTime(videoRef.current?.currentTime ?? start)}
        onError={() => onError(url)}
        onPlaying={() => onPlaying(url)}
        onPause={onPaused}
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
