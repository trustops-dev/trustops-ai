import type { ReactNode } from "react";
import { AppShell } from "../../components/layout/app-shell";

export default function TracesLayout({ children }: Readonly<{ children: ReactNode }>) {
  return <AppShell>{children}</AppShell>;
}
