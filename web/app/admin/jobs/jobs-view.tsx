"use client";

import { useCallback, useEffect, useState } from "react";
import type { AdminCopy } from "@/lib/config";

type Attempt = {
  id: string;
  kind: string;
  status: string;
  attempt: number;
  queued_at: string;
  took_seconds: number | null;
  error: string | null;
  vendor_cost_microcents: number;
  account_email: string | null;
  retryable: boolean;
  analysis: { id: string; refunded: boolean; refundable: boolean } | null;
};

type Totals = {
  vendor_cost_microcents: number;
  source_seconds: number;
  cost_per_source_hour_microcents: number | null;
};

type State =
  | { status: "loading" }
  | { status: "ready"; jobs: Attempt[]; totals: Totals }
  | { status: "signed_out" }
  | { status: "not_admin" }
  | { status: "failed" };

// 1 dollar = 100 cents = 1,000,000 microcents.
function dollars(microcents: number): string {
  return `$${(microcents / 1_000_000).toFixed(4)}`;
}

async function detailOf(response: Response, fallback: string): Promise<string> {
  try {
    const body = await response.json();
    return typeof body.detail === "string" ? body.detail : fallback;
  } catch {
    return fallback;
  }
}

export function JobsView({
  copy,
  modelledMicrocents,
}: {
  copy: AdminCopy;
  modelledMicrocents: number;
}) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [jobs, costs] = await Promise.all([
        fetch("/api/admin/jobs"),
        fetch("/api/admin/job-costs"),
      ]);
      if (jobs.status === 401) return setState({ status: "signed_out" });
      if (jobs.status === 403) return setState({ status: "not_admin" });
      if (!jobs.ok || !costs.ok) return setState({ status: "failed" });
      setState({
        status: "ready",
        jobs: (await jobs.json()).jobs,
        totals: (await costs.json()).totals,
      });
    } catch {
      setState({ status: "failed" });
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(key: string, request: () => Promise<Response>, onOk: (body: Record<string, unknown>) => string) {
    setBusy(key);
    try {
      const response = await request();
      setNotice(
        response.ok ? onOk(await response.json()) : await detailOf(response, copy.request_failed)
      );
      await load();
    } catch {
      setNotice(copy.request_failed);
    } finally {
      setBusy(null);
    }
  }

  function retry(job: Attempt) {
    void act(
      `retry-${job.id}`,
      () => fetch(`/api/admin/jobs/${job.id}/retry`, { method: "POST" }),
      (body) => copy.retried.replace("{attempt}", String(body.attempt))
    );
  }

  function refund(analysisId: string) {
    void act(
      `refund-${analysisId}`,
      () => fetch(`/api/admin/analyses/${analysisId}/refund`, { method: "POST" }),
      (body) =>
        body.refunded ? copy.refund_done.replace("{credits}", String(body.amount)) : copy.refund_already
    );
  }

  if (state.status === "loading") return null;
  if (state.status === "signed_out") return <p className="text-neutral-600">{copy.not_signed_in}</p>;
  if (state.status === "not_admin") return <p className="text-neutral-600">{copy.not_admin}</p>;
  if (state.status === "failed") return <p className="text-sm text-red-600">{copy.request_failed}</p>;

  const { jobs, totals } = state;
  const hours = totals.source_seconds / 3600;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold">{copy.jobs_title}</h1>
        <p className="text-neutral-600">{copy.jobs_lead}</p>
      </div>

      <section className="rounded border border-neutral-200 p-4">
        <h2 className="font-medium">{copy.cost_title}</h2>
        <p>
          {totals.cost_per_source_hour_microcents === null
            ? copy.cost_no_data
            : copy.cost_measured_template
                .replace("{cost}", dollars(totals.cost_per_source_hour_microcents))
                .replace("{hours}", hours.toFixed(2))}
        </p>
        <p className="text-sm text-neutral-500">
          {copy.cost_modelled_template.replace("{cost}", dollars(modelledMicrocents))}
        </p>
      </section>

      {notice && <p className="text-sm text-neutral-700">{notice}</p>}

      {jobs.length === 0 ? (
        <p className="text-neutral-600">{copy.empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-neutral-500">
              <tr>
                <th className="p-2">{copy.column_kind}</th>
                <th className="p-2">{copy.column_status}</th>
                <th className="p-2">{copy.column_attempt}</th>
                <th className="p-2">{copy.column_account}</th>
                <th className="p-2">{copy.column_queued}</th>
                <th className="p-2">{copy.column_took}</th>
                <th className="p-2">{copy.column_cost}</th>
                <th className="p-2">{copy.column_error}</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id} className="border-t border-neutral-100 align-top">
                  <td className="p-2">{job.kind}</td>
                  <td className="p-2">{job.status}</td>
                  <td className="p-2">{job.attempt}</td>
                  <td className="p-2">{job.account_email ?? ""}</td>
                  <td className="p-2">{new Date(job.queued_at).toLocaleString()}</td>
                  <td className="p-2">{job.took_seconds === null ? "" : `${job.took_seconds.toFixed(1)}s`}</td>
                  <td className="p-2">{dollars(job.vendor_cost_microcents)}</td>
                  <td className="p-2 text-red-600">{job.error ?? ""}</td>
                  <td className="flex gap-2 p-2">
                    {job.retryable && (
                      <button
                        className="rounded bg-neutral-900 px-3 py-1 text-white disabled:opacity-50"
                        disabled={busy !== null}
                        onClick={() => retry(job)}
                      >
                        {copy.retry}
                      </button>
                    )}
                    {job.analysis?.refundable && (
                      <button
                        className="rounded border border-neutral-300 px-3 py-1 disabled:opacity-50"
                        disabled={busy !== null}
                        onClick={() => refund(job.analysis!.id)}
                      >
                        {copy.refund}
                      </button>
                    )}
                    {job.analysis?.refunded && (
                      <span className="text-neutral-500">{copy.refunded}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
