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

export type AppConfig = {
  stages: Record<string, string>;
  copy: {
    sign_in: SignInCopy;
    redeem: RedeemCopy;
    source_video: SourceVideoCopy;
    account: AccountCopy;
  };
  source_video: {
    part_size_bytes: number;
    poll_interval_ms: number;
    max_resume_attempts: number;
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
