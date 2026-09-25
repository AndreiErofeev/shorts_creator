"use client";

import type { CSSProperties } from "react";
import type { CaptionStyleTokens } from "@/lib/config";

export type TimedWord = { text: string; start: number; end: number };

type Line = { words: TimedWord[]; start: number; end: number };

function toLines(words: TimedWord[], perLine: number): Line[] {
  const lines: Line[] = [];
  for (let i = 0; i < words.length; i += Math.max(1, perLine)) {
    const chunk = words.slice(i, i + Math.max(1, perLine));
    lines.push({ words: chunk, start: chunk[0].start, end: chunk[chunk.length - 1].end });
  }
  return lines;
}

/** ADR 0005: Caption Style preview as a browser overlay off the transcript's word
 * timestamps and the /config style tokens -- representative, not pixel-exact, and no
 * render. `height` is the rendered video's height in px; every size token is a ratio of it. */
export function CaptionOverlay({
  words,
  currentTime,
  tokens,
  height,
}: {
  words: TimedWord[];
  currentTime: number;
  tokens: CaptionStyleTokens;
  height: number;
}) {
  const lines = toLines(words, tokens.words_per_line);
  const line = lines.find(
    (candidate, index) =>
      currentTime >= candidate.start &&
      currentTime < (lines[index + 1]?.start ?? candidate.end)
  );
  if (!line || height <= 0) return null;

  const margin = tokens.margin_ratio * height;
  const placement: CSSProperties =
    tokens.position === "top"
      ? { top: margin }
      : tokens.position === "bottom"
        ? { bottom: margin }
        : { top: "50%", transform: "translateY(-50%)" };
  const outline = tokens.outline_color
    ? `${Math.max(1, tokens.outline_ratio * height)}px ${tokens.outline_color}`
    : undefined;

  return (
    <div
      className="pointer-events-none absolute inset-x-0 flex justify-center px-2 text-center"
      style={placement}
    >
      <span
        style={{
          fontFamily: tokens.font_family,
          fontWeight: tokens.font_weight,
          fontSize: tokens.font_size_ratio * height,
          lineHeight: tokens.line_height,
          color: tokens.text_color,
          textTransform: tokens.uppercase ? "uppercase" : undefined,
          WebkitTextStroke: outline,
          paintOrder: "stroke fill",
          background: tokens.box_color || undefined,
          padding: tokens.box_color
            ? `${tokens.box_padding_y_em}em ${tokens.box_padding_x_em}em`
            : undefined,
          borderRadius: tokens.box_color ? `${tokens.box_radius_em}em` : undefined,
        }}
      >
        {line.words.map((word, index) => {
          const active =
            tokens.highlight_mode === "word" && currentTime >= word.start && currentTime < word.end;
          return (
            <span key={index} style={active ? { color: tokens.highlight_color } : undefined}>
              {index > 0 ? " " : ""}
              {word.text}
            </span>
          );
        })}
      </span>
    </div>
  );
}
