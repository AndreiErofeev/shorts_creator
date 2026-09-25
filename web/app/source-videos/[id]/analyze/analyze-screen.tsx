"use client";

import { useState } from "react";
import type { AppConfig } from "@/lib/config";
import { AnalyzeView } from "./analyze-view";
import { CandidatesList } from "./candidates-list";
import { LanguagePicker } from "./language-picker";

/** Lets a confirm in AnalyzeView restart the language picker's read, since detection only
 * begins once the Analysis Job runs. Also carries the confirmed analysisId so the
 * Candidates list (KAN-94 D6) knows which Analysis to poll. */
export function AnalyzeScreen({ sourceVideoId, config }: { sourceVideoId: string; config: AppConfig }) {
  const [confirmations, setConfirmations] = useState(0);
  const [analysisId, setAnalysisId] = useState<string | null>(null);

  function handleConfirmed(id: string) {
    setConfirmations((count) => count + 1);
    setAnalysisId(id);
  }

  return (
    <>
      <AnalyzeView
        sourceVideoId={sourceVideoId}
        copy={config.copy.analysis}
        analysisConfig={config.analysis}
        onConfirmed={handleConfirmed}
      />
      <LanguagePicker
        sourceVideoId={sourceVideoId}
        copy={config.copy.source_video_language}
        options={config.source_video_language.options}
        pollIntervalMs={config.source_video.poll_interval_ms}
        refreshKey={confirmations}
      />
      {analysisId && (
        <CandidatesList
          sourceVideoId={sourceVideoId}
          analysisId={analysisId}
          copy={config.copy.analysis}
          pollIntervalMs={config.source_video.poll_interval_ms}
          maxPollAttempts={config.analysis.candidates_max_poll_attempts}
          onRetried={handleConfirmed}
        />
      )}
    </>
  );
}
