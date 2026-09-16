import { Redeemer } from "./redeemer";
import { loadConfig } from "@/lib/config";

export default async function RedeemPage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const [config, params] = await Promise.all([loadConfig(), searchParams]);

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <Redeemer token={params.token ?? null} copy={config.copy.redeem} />
    </main>
  );
}
