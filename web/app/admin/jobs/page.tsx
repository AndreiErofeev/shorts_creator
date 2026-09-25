import { JobsView } from "./jobs-view";
import { loadConfig } from "@/lib/config";

export default async function AdminJobsPage() {
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-6xl flex-col gap-6 px-6 py-10">
      <JobsView
        copy={config.copy.admin}
        modelledMicrocents={config.admin.modelled_cost_per_source_hour_microcents}
      />
    </main>
  );
}
