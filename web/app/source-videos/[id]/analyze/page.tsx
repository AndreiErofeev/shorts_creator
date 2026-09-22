import { AnalyzeScreen } from "./analyze-screen";
import { loadConfig } from "@/lib/config";

export default async function AnalyzePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <AnalyzeScreen sourceVideoId={id} config={config} />
    </main>
  );
}
