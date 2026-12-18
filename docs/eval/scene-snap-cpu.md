# Scene-snap CPU cost (KAN-95/D7)

Real `FfmpegMedia.scene_cuts` (PySceneDetect 0.7.1 `AdaptiveDetector`, defaults) run
against the 6 RU clips the KAN-13 prototype cut from `ru-news` (DeepSeek V4 Flash run)
(local files outside the repo, not URLs — signed-URL fetch is unverified by the suite like the rest of
`FfmpegMedia`). Each clip's own start (0s) and end (its duration) stood in for two
surviving Candidate boundaries; window = `[b-2, b+2]`, clamped at 0, matching the guard
chain exactly. `time.process_time()` wrapped each window's `seek()` + `detect_scenes()`
call (adapter code, not a synthetic benchmark).

| clip | duration | start-window CPU s | end-window CPU s |
|---|---|---|---|
| clip01 | 21.8s | 0.383 | 0.350 |
| clip02 | 47.1s | 0.337 | 0.535 |
| clip03 | 26.4s | 0.376 | 0.429 |
| clip04 | 29.0s | 0.499 | 0.438 |
| clip05 | 28.2s | 0.430 | 0.460 |
| clip06 | 85.6s | 0.472 | 0.606 |

**12 windows, 5.315 CPU-s total → 0.443 CPU-s/window, 0.886 CPU-s/Candidate (2 windows).**

## Comparison to ADR 0003

ADR 0003 claims "≈13 CPU-seconds per Analysis, not ≈10 CPU-seconds per source minute."
At the shipped **default** `candidate_count` (10, `defaults.toml`): 10 × 0.886 ≈ **8.9
CPU-s** — below the ADR's ≈13, not a match to it; 0.886 CPU-s/Candidate is also a floor,
not a full per-Candidate cost, since it excludes `open_video()` (untimed here, one per
clip) while the real pipeline calls `scene_cuts` — and therefore `open_video` — once per
surviving Candidate, not once per Analysis. The ADR's own number is reached only at
`candidate_count ≈ 15` (13 / 0.886), an available option, not the default. Either way,
the per-source-minute alternative ADR 0003 rejects would cost ~10 CPU-s × 8 min ≈ 80
CPU-s for just the RU fixture alone — ~6× the ADR's own ≈13 and ~9× the default's ≈8.9
— confirms windowing (±2s around surviving boundaries only, not a full-source scan) is
what makes the guard cheap, and that cost scales with `candidate_count`, not source
length.

## Method notes

- `AdaptiveDetector` defaults (`adaptive_threshold=3.0`) — same as
  `scene_snap_adaptive_threshold`'s own default in `defaults.toml`.
- One `open_video()` per clip (not timed) + fresh `SceneManager()` per window (timed,
  includes `seek()`), matching `FfmpegMedia.scene_cuts`'s own per-Analysis-call shape
  (one open, N windows).
- Real cuts were found in 2 of 12 windows (clip03 start, clip05 end) — plausible given
  each window is a hard-cut candidate boundary from a real edited video.
- Script: `measure_scene_cpu_real_adapter.py` (ad hoc, not checked in) — rerun via
  `FfmpegMedia(blob_store=<local-path stub>).scene_cuts(clip_path, windows=[...])`.
