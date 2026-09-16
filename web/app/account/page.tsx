import { AccountView } from "./account-view";
import { loadConfig } from "@/lib/config";

export default async function AccountPage() {
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <AccountView copy={config.copy.account} />
    </main>
  );
}
