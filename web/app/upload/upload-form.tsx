"use client";

import { useRef, useState } from "react";
import type { AppConfig, SourceVideoCopy } from "@/lib/config";

type Stage = "picking" | "uploading" | "processing" | "ready" | "failed" | "error";

type UploadPart = { part_number: number; url: string };

type CreateResponse = {
  id: string;
  upload: { key: string; upload_id: string; parts: UploadPart[] };
};

type ResumeResponse = { completed_parts: number[]; upload: { parts: UploadPart[] } };

type ReadResponse = { stage: string; stage_label: string; message: string | null };

export function UploadForm({
  copy,
  stages,
  sourceVideoConfig,
}: {
  copy: SourceVideoCopy;
  stages: Record<string, string>;
  sourceVideoConfig: AppConfig["source_video"];
}) {
  const {
    part_size_bytes: partSizeBytes,
    poll_interval_ms: pollIntervalMs,
    max_resume_attempts: maxResumeAttempts,
  } = sourceVideoConfig;
  const [file, setFile] = useState<File | null>(null);
  const [rightsAttested, setRightsAttested] = useState(false);
  const [stage, setStage] = useState<Stage>("picking");
  const [uploadedBytes, setUploadedBytes] = useState(0);
  const [stageLabel, setStageLabel] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<File | null>(null);

  async function uploadParts(parts: UploadPart[]) {
    const selected = fileRef.current!;
    for (const part of parts) {
      const start = (part.part_number - 1) * partSizeBytes;
      const chunk = selected.slice(start, Math.min(start + partSizeBytes, selected.size));
      const response = await fetch(part.url, { method: "PUT", body: chunk });
      if (!response.ok) throw new Error("part upload failed");
      setUploadedBytes((bytes) => bytes + chunk.size);
    }
  }

  async function uploadWithResume(sourceVideoId: string, parts: UploadPart[]) {
    let remaining = parts;
    for (let attempt = 0; attempt < maxResumeAttempts; attempt++) {
      try {
        await uploadParts(remaining);
        return;
      } catch {
        const resumed: ResumeResponse = await fetch(
          `/api/source-videos/${sourceVideoId}/upload`
        ).then((r) => r.json());
        remaining = resumed.upload.parts;
        if (remaining.length === 0) return;
      }
    }
    throw new Error("upload did not complete after retrying");
  }

  async function pollUntilTerminal(sourceVideoId: string) {
    while (true) {
      const read: ReadResponse = await fetch(`/api/source-videos/${sourceVideoId}`).then((r) =>
        r.json()
      );
      setStageLabel(read.stage_label);
      // Stage keys are stable protocol identifiers (see domain/source_video.py); only the
      // label shown to the creator comes from copy.
      if (read.stage === "ready") {
        setStage("ready");
        return;
      }
      if (read.stage === "receive_failed") {
        setStage("failed");
        // read.message is the one case where the API sends a full sentence instead of a
        // reason code to map through `copy` — see the note on SourceVideoCopy in config.ts.
        setError(read.message ?? copy.upload_failed);
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));
    }
  }

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!file || !rightsAttested) return;
    fileRef.current = file;
    setError(null);
    setStage("uploading");
    setUploadedBytes(0);

    try {
      const createResponse = await fetch("/api/source-videos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: "upload",
          filename: file.name,
          declared_bytes: file.size,
          rights_attested: rightsAttested,
        }),
      });
      if (!createResponse.ok) {
        const body = await createResponse.json().catch(() => null);
        // Same departure as read.message below: the size-limit rejection is server-rendered.
        setError(typeof body?.detail === "string" ? body.detail : copy.upload_failed);
        setStage("error");
        return;
      }
      const created: CreateResponse = await createResponse.json();

      await uploadWithResume(created.id, created.upload.parts);

      const completeResponse = await fetch(`/api/source-videos/${created.id}/complete`, {
        method: "POST",
      });
      if (!completeResponse.ok) {
        // 409 is KAN-112's attempt-cap refusal, server-rendered like the create path's; other
        // statuses carry reason codes, not copy.
        const body =
          completeResponse.status === 409 ? await completeResponse.json().catch(() => null) : null;
        setError(typeof body?.detail === "string" ? body.detail : copy.upload_failed);
        setStage("error");
        return;
      }

      setStage("processing");
      await pollUntilTerminal(created.id);
    } catch {
      setError(copy.upload_failed);
      setStage("error");
    }
  }

  if (stage === "ready") {
    return <p className="text-lg">{stageLabel ?? stages.ready}</p>;
  }

  if (stage === "uploading" || stage === "processing") {
    const percent = file ? Math.round((uploadedBytes / file.size) * 100) : 0;
    return (
      <div className="flex flex-col gap-3">
        <p className="text-lg">
          {stageLabel ?? (stage === "uploading" ? stages.receiving : stages.received)}
        </p>
        {stage === "uploading" && (
          <div className="h-2 w-full overflow-hidden rounded-full bg-neutral-200">
            <div className="h-full bg-neutral-900" style={{ width: `${percent}%` }} />
          </div>
        )}
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <input
        type="file"
        accept="video/*"
        required
        onChange={(event) => setFile(event.target.files?.[0] ?? null)}
      />

      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={rightsAttested}
          onChange={(event) => setRightsAttested(event.target.checked)}
        />
        {copy.rights_attestation_label}
      </label>

      {error && <p className="text-sm text-red-600">{error}</p>}

      <button
        type="submit"
        disabled={!file || !rightsAttested}
        className="rounded-lg bg-neutral-900 px-4 py-2.5 font-medium text-white disabled:opacity-50"
      >
        {copy.submit}
      </button>
    </form>
  );
}
