import type { Metadata } from "next";
import { safeNextPath } from "../../lib/session-constants";
import { signIn } from "./actions";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in · TrustOps AI" };

type LoginPageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const first = (value: string | string[] | undefined): string | undefined =>
  Array.isArray(value) ? value[0] : value;

export default async function LoginPage({ searchParams }: LoginPageProps) {
  const params = await searchParams;
  const next = safeNextPath(first(params.next));
  const notice =
    first(params.reason) === "expired" ? "Your session has ended. Sign in again to continue." : undefined;

  return (
    <main className="app-main login-main">
      <section className="login-card" aria-labelledby="login-title">
        <p className="login-card__product">TrustOps AI</p>
        <h1 id="login-title">Sign in</h1>
        <LoginForm action={signIn} next={next} notice={notice} />
      </section>
    </main>
  );
}
