export type SignInCopy = {
  title: string;
  subtitle: string;
  email_label: string;
  email_placeholder: string;
  submit: string;
  sent_title: string;
  sent_notice: string;
  invalid_email: string;
  request_failed: string;
};

export type RedeemCopy = {
  title: string;
  expired: string;
  success: string;
};

export type SourceVideoCopy = {
  rights_attestation_label: string;
  submit: string;
  upload_failed: string;
  // No too_large/too_long here, unlike every other copy key: max_bytes and
  // max_duration_seconds are deliberately excluded from /config (server/source_video in
  // defaults.toml, enforced by a backend test), so there is no number for a client-held
  // template to interpolate. The API formats those two full sentences server-side instead
  // and the frontend echoes response.detail / read.message verbatim — see upload-form.tsx.
};

export type AccountCopy = {
  title: string;
  balance_label: string;
  source_video_retention_label: string;
  clip_retention_label: string;
  not_signed_in: string;
  request_failed: string;
};

export type AnalysisCopy = {
  title: string;
  price_template: string;
  preset_label: string;
  range_template: string;
  count_label: string;
  confirm: string;
  confirmed: string;
  confirmed_already_paid: string;
  not_ready: string;
  too_short_for_any_count: string;
  count_not_offered: string;
  invalid_request: string;
  insufficient_balance: string;
  request_credits_cta: string;
  confirm_failed: string;
  preset_labels: Record<string, string>;
  // KAN-94: the Candidates list on the same screen, once Segmentation has run.
  candidates_title: string;
  candidates_empty: string;
  // Server-rendered with {returned}/{requested} already interpolated (AC3) — read
  // straight off the candidates response's own `note`, not built from this template
  // client-side; kept here only so /config's completeness tests can pin it exists.
  candidates_shortfall_template: string;
  tier_labels: Record<string, string>;
  // D13 fix 5 (review-repair 1): shown once polling gives up after
  // analysis.candidates_max_poll_attempts consecutive failures, instead of the poll
  // loop retrying silently forever with nothing rendered.
  candidates_poll_failed: string;
  // KAN-96: a failed (zero-Candidate, refunded) Analysis — retry CTA, or the plain
  // statement once it is withdrawn. The candidates response says which applies.
  failed_refunded: string;
  retry_cta: string;
  retry_withdrawn: string;
  retry_not_available: string;
  retry_failed: string;
};

// KAN-98: the review screen. Templates carry {count}; nothing here is hard-coded client-side.
export type ReviewCopy = {
  suggestion_title: string;
  suggestion_body: string;
  suggestion_cta: string;
  keep: string;
  skip: string;
  kept: string;
  skipped: string;
  play: string;
  stop: string;
  caption_preview_toggle: string;
  caption_style_label: string;
  caption_style_labels: Record<string, string>;
  adjust: string;
  adjust_empty: string;
  preview_pending: string;
  preview_unavailable: string;
  update_failed: string;
  length_label: string;
  rerun_cta: string;
  rerun_placeholder: string;
  rerun_remaining_template: string;
  rerun_running: string;
  rerun_spent: string;
  rerun_not_available: string;
  rerun_last_failed: string;
  rerun_request_failed: string;
};

// ADR 0005: shared with the libass generator, so the overlay and a Render cannot drift.
// Ratios are of the video's height.
export type CaptionStyleTokens = {
  font_family: string;
  font_weight: number;
  font_size_ratio: number;
  position: "top" | "center" | "bottom";
  margin_ratio: number;
  text_color: string;
  outline_color: string;
  outline_ratio: number;
  box_color: string;
  box_padding_y_em: number;
  box_padding_x_em: number;
  box_radius_em: number;
  highlight_mode: "none" | "word";
  highlight_color: string;
  uppercase: boolean;
  line_height: number;
  words_per_line: number;
};

// KAN-99: the admin Jobs panel. Templates carry {attempt}/{credits}/{cost}/{hours}.
export type AdminCopy = {
  jobs_title: string;
  jobs_lead: string;
  not_signed_in: string;
  not_admin: string;
  request_failed: string;
  empty: string;
  column_kind: string;
  column_status: string;
  column_attempt: string;
  column_account: string;
  column_queued: string;
  column_took: string;
  column_cost: string;
  column_error: string;
  retry: string;
  retried: string;
  refund: string;
  refunded: string;
  refund_done: string;
  refund_already: string;
  refund_note: string;
  retry_not_failed: string;
  retry_kind_unsupported: string;
  refund_not_finished: string;
  cost_title: string;
  cost_measured_template: string;
  cost_modelled_template: string;
  cost_no_data: string;
};

export type SourceVideoLanguageCopy = {
  label: string;
  detected_note: string;
  not_detected: string;
  save_failed: string;
  unsupported: string;
};

export type AnalysisPreset = {
  lo_seconds: number;
  hi_seconds: number;
  default: boolean;
};

export type AppConfig = {
  stages: Record<string, string>;
  copy: {
    sign_in: SignInCopy;
    redeem: RedeemCopy;
    source_video: SourceVideoCopy;
    account: AccountCopy;
    analysis: AnalysisCopy;
    source_video_language: SourceVideoLanguageCopy;
    review: ReviewCopy;
    admin: AdminCopy;
  };
  admin: {
    modelled_cost_per_source_hour_microcents: number;
  };
  review: {
    suggestion_count: number;
  };
  caption_styles: Record<string, CaptionStyleTokens>;
  source_video: {
    part_size_bytes: number;
    poll_interval_ms: number;
    max_resume_attempts: number;
  };
  source_video_language: {
    // ISO 639-1 code -> label; the PATCH route accepts only these keys.
    options: Record<string, string>;
  };
  analysis: {
    // typical_clip_seconds and the absolute 15s/300s clamp are server-only (D4) — the
    // client only ever needs a preset's own lo/hi and the count universe below.
    candidate_count_options: number[];
    default_candidate_count: number;
    presets: Record<string, AnalysisPreset>;
    // D13 fix 5: candidates-list.tsx's poll cap (consecutive failures), not a total
    // attempt count — a run of successes resets it.
    candidates_max_poll_attempts: number;
  };
};

const apiOrigin = process.env.VIDREZO_API_ORIGIN ?? "http://localhost:8000";

/** Every user-visible string comes from here. Nothing in this app hard-codes copy. */
export async function loadConfig(): Promise<AppConfig> {
  const response = await fetch(`${apiOrigin}/config`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`/config returned ${response.status}`);
  }
  return response.json();
}
