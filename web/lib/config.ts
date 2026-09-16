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
  copy: { sign_in: SignInCopy; redeem: RedeemCopy; account: AccountCopy };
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
