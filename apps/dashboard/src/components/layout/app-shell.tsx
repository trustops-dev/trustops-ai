import Link from "next/link";
import type { ReactNode } from "react";
import { signOut } from "../../app/auth/actions";

/**
 * Chrome for signed-in screens. Only Trace Explorer is live this sprint, so it is the
 * only item; the other five screens join the navigation when they stop being mocks.
 */
export const AppShell = ({ children }: { children: ReactNode }) => (
  <div className="shell">
    <a className="skip-link" href="#main-content">
      Skip to content
    </a>
    <header className="shell__bar">
      <p className="shell__brand">TrustOps AI</p>
      <nav aria-label="Main">
        <ul className="shell__nav">
          <li>
            <Link href="/traces" aria-current="page">
              Trace Explorer
            </Link>
          </li>
        </ul>
      </nav>
      <form action={signOut} className="shell__signout">
        <button type="submit" className="button">
          Sign out
        </button>
      </form>
    </header>
    <main id="main-content" className="app-main">
      {children}
    </main>
  </div>
);
