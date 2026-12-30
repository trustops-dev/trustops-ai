import { getSessionToken } from "../session";
import {
  AccessDeniedError,
  ApiUnavailableError,
  MalformedResponseError,
  NotFoundError,
  SessionExpiredError,
} from "./errors";

/**
 * Server-side HTTP client for the TrustOps API. Every authenticated call attaches
 * the session token; a 401 becomes SessionExpiredError so the caller can send the
 * user back to sign-in. The browser never sees the token or the API address.
 */

const DEFAULT_API_URL = "http://127.0.0.1:8000";
const REQUEST_TIMEOUT_MS = 10_000;

export const apiBaseUrl = (): string =>
  (process.env.TRUSTOPS_API_URL ?? DEFAULT_API_URL).replace(/\/+$/, "");

type RequestOptions = {
  method?: "GET" | "POST";
  query?: Record<string, string | number | undefined>;
  body?: unknown;
  /** Set false for the sign-in call, which has no token yet. */
  authenticated?: boolean;
  resource?: string;
};

const buildUrl = (path: string, query: RequestOptions["query"]): string => {
  const url = new URL(`${apiBaseUrl()}${path}`);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== "") url.searchParams.set(key, String(value));
  }
  return url.toString();
};

export const apiRequest = async (path: string, options: RequestOptions = {}): Promise<unknown> => {
  const { method = "GET", query, body, authenticated = true, resource = "The resource" } = options;
  const headers: Record<string, string> = { Accept: "application/json" };

  if (authenticated) {
    const token = await getSessionToken();
    if (!token) throw new SessionExpiredError();
    headers.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined) headers["Content-Type"] = "application/json";

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch {
    throw new ApiUnavailableError();
  }

  if (response.status === 401) throw new SessionExpiredError();
  if (response.status === 403) throw new AccessDeniedError();
  if (response.status === 404) throw new NotFoundError(resource);
  if (!response.ok) throw new ApiUnavailableError(response.status);

  try {
    return await response.json();
  } catch {
    throw new MalformedResponseError("a response body");
  }
};
