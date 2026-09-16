import { UploadForm } from "./upload-form";
import { loadConfig } from "@/lib/config";

export default async function UploadPage() {
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <UploadForm
        copy={config.copy.source_video}
        stages={config.stages}
        sourceVideoConfig={config.source_video}
      />
    </main>
  );
}
