"use server";

import { redirect } from "next/navigation";
import { clearSession } from "../../lib/session";

export const signOut = async (): Promise<void> => {
  await clearSession();
  redirect("/login");
};
