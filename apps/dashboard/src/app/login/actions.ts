"use server";

import { redirect } from "next/navigation";
import { ApiUnavailableError, MalformedResponseError, SessionExpiredError } from "../../lib/api/errors";
import { apiRequest } from "../../lib/api/client";
import { isRecord } from "../../lib/api/parse";
import { safeNextPath } from "../../lib/session-constants";
import { setSession } from "../../lib/session";
import { validateCredentials, type LoginState } from "./validation";

/** One message for every credential failure, so the form never reveals which part was wrong. */
const INVALID_CREDENTIALS = "The email or password is incorrect. Check both and try again.";
const SIGN_IN_UNAVAILABLE = "Sign-in is unavailable right now. Try again in a moment.";

type SignInOutcome =
  | { kind: "signed-in"; token: string; expiresIn: number }
  | { kind: "rejected" }
  | { kind: "unavailable" };

const requestSignIn = async (email: string, password: string): Promise<SignInOutcome> => {
  try {
    const body = await apiRequest("/v1/auth/login", {
      method: "POST",
      body: { email, password },
      authenticated: false,
      resource: "Sign-in",
    });
    if (!isRecord(body) || typeof body.access_token !== "string" || body.access_token.length === 0) {
      throw new MalformedResponseError("a sign-in response");
    }
    const expiresIn = typeof body.expires_in === "number" && body.expires_in > 0 ? body.expires_in : 3600;
    return { kind: "signed-in", token: body.access_token, expiresIn };
  } catch (error) {
    // 401 maps to SessionExpiredError in the client; for sign-in it means wrong credentials.
    if (error instanceof SessionExpiredError) return { kind: "rejected" };
    // The API may also answer a malformed credential with 400 or 422.
    if (error instanceof ApiUnavailableError && error.status !== null && error.status < 500) {
      return { kind: "rejected" };
    }
    return { kind: "unavailable" };
  }
};

export const signIn = async (_previous: LoginState, formData: FormData): Promise<LoginState> => {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  const next = safeNextPath(String(formData.get("next") ?? ""));

  const fieldErrors = validateCredentials(email, password);
  if (fieldErrors) return { email, error: null, fieldErrors };

  const outcome = await requestSignIn(email, password);
  if (outcome.kind === "rejected") return { email, error: INVALID_CREDENTIALS };
  if (outcome.kind === "unavailable") return { email, error: SIGN_IN_UNAVAILABLE };

  await setSession(outcome.token, outcome.expiresIn);
  redirect(next);
};
