import { AnalyzeScreen } from "./analyze-screen";
import { loadConfig } from "@/lib/config";

export default async function AnalyzePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
}) {
  const { id } = await params;
  const { analysis } = await searchParams;
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <AnalyzeScreen
        sourceVideoId={id}
        config={config}
        initialAnalysisId={typeof analysis === "string" ? analysis : null}
      />
    </main>
  );
}
