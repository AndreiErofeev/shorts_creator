"use client";

import { useState } from "react";
import type { AppConfig } from "@/lib/config";
import { AnalyzeView } from "./analyze-view";
import { LanguagePicker } from "./language-picker";

/** Lets a confirm in AnalyzeView restart the language picker's read, since detection only
 * begins once the Analysis Job runs. */
export function AnalyzeScreen({ sourceVideoId, config }: { sourceVideoId: string; config: AppConfig }) {
  const [confirmations, setConfirmations] = useState(0);

  return (
    <>
      <AnalyzeView
        sourceVideoId={sourceVideoId}
        copy={config.copy.analysis}
        analysisConfig={config.analysis}
        onConfirmed={() => setConfirmations((count) => count + 1)}
      />
      <LanguagePicker
        sourceVideoId={sourceVideoId}
        copy={config.copy.source_video_language}
        options={config.source_video_language.options}
        pollIntervalMs={config.source_video.poll_interval_ms}
        refreshKey={confirmations}
      />
    </>
  );
}
