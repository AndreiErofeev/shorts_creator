import { SignInForm } from "./sign-in-form";
import { loadConfig } from "@/lib/config";

export default async function SignInPage() {
  const config = await loadConfig();

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6">
      <SignInForm copy={config.copy.sign_in} />
    </main>
  );
}
