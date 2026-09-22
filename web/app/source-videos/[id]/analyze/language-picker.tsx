"use client";

import { useEffect, useState } from "react";
import type { SourceVideoLanguageCopy } from "@/lib/config";

type ReadResponse = { stage: string; language: string | null };

/** Shows the spoken language ASR detected and lets the creator correct it (KAN-93). A
 * correction made before the Analysis runs becomes ASR's language hint; detection never
 * overwrites it. Polls only while an Analysis is running and nothing is detected yet;
 * `refreshKey` changing (a confirm on this page) starts a fresh read. */
export function LanguagePicker({
  sourceVideoId,
  copy,
  options,
  pollIntervalMs,
  refreshKey,
}: {
  sourceVideoId: string;
  copy: SourceVideoLanguageCopy;
  options: Record<string, string>;
  pollIntervalMs: number;
  refreshKey: number;
}) {
  const [language, setLanguage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (language !== null) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    async function poll() {
      try {
        const response = await fetch(`/api/source-videos/${sourceVideoId}`);
        if (response.ok) {
          const read = (await response.json()) as ReadResponse;
          if (cancelled) return;
          if (read.language !== null) {
            setLanguage(read.language);
            return;
          }
          if (read.stage !== "analyzing") return;
        }
      } catch {
        // A dropped poll is retried on the next tick; nothing to tell the creator yet.
      }
      if (!cancelled) timer = setTimeout(poll, pollIntervalMs);
    }

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [sourceVideoId, language, pollIntervalMs, refreshKey]);

  async function choose(next: string) {
    const previous = language;
    setLanguage(next);
    setError(null);
    try {
      const response = await fetch(`/api/source-videos/${sourceVideoId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ language: next }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        setLanguage(previous);
        setError(typeof body?.detail === "string" ? body.detail : copy.save_failed);
      }
    } catch {
      setLanguage(previous);
      setError(copy.save_failed);
    }
  }

  return (
    <div className="mt-8 flex flex-col gap-2">
      <label htmlFor="source-language" className="text-sm font-medium text-neutral-500">
        {copy.label}
      </label>
      <select
        id="source-language"
        value={language ?? ""}
        onChange={(event) => choose(event.target.value)}
        className="rounded-lg border border-neutral-300 px-3 py-2 text-sm"
      >
        {language === null && (
          <option value="" disabled>
            {copy.not_detected}
          </option>
        )}
        {language !== null && !(language in options) && (
          <option value={language} disabled>
            {language}
          </option>
        )}
        {Object.entries(options).map(([code, label]) => (
          <option key={code} value={code}>
            {label}
          </option>
        ))}
      </select>
      <p className="text-xs text-neutral-500">{copy.detected_note}</p>
      {error && <p className="text-sm text-red-600">{error}</p>}
    </div>
  );
}
