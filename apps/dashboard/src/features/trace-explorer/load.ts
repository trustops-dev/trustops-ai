import {
  AccessDeniedError,
  ApiUnavailableError,
  MalformedResponseError,
  NotFoundError,
  SessionExpiredError,
} from "../../lib/api/errors";
import { fetchApplications, fetchTraceDetail, fetchTraceList } from "../../lib/api/traces";
import type { ApplicationOption, TraceDetail, TraceListPage } from "../../types/traces";
import type { TraceFilters } from "./filters";

/**
 * Data loading for the two live screens. Failures become explicit view states, so
 * a slow, unreachable or malformed API never produces a broken page. The only
 * thing a loader does not handle is an expired session: callers redirect for that.
 */

export type ViewErrorKind = "unavailable" | "malformed" | "denied" | "not-found";

export type LoadResult<T> = { status: "ok"; data: T } | { status: "error"; error: ViewErrorKind };

export type Loaded<T> = { expired: true } | { expired: false; result: T };

const classify = (error: unknown): ViewErrorKind | "expired" => {
  if (error instanceof SessionExpiredError) return "expired";
  if (error instanceof AccessDeniedError) return "denied";
  if (error instanceof NotFoundError) return "not-found";
  if (error instanceof MalformedResponseError) return "malformed";
  if (error instanceof ApiUnavailableError) return "unavailable";
  return "unavailable";
};

const settle = async <T>(work: Promise<T>): Promise<LoadResult<T> | "expired"> => {
  try {
    return { status: "ok", data: await work };
  } catch (error) {
    const kind = classify(error);
    return kind === "expired" ? "expired" : { status: "error", error: kind };
  }
};

export type ExplorerResult = {
  list: LoadResult<TraceListPage>;
  /** Filter choices. Failing to load them must not hide the table. */
  applications: LoadResult<ApplicationOption[]>;
};

export const loadExplorer = async (filters: TraceFilters): Promise<Loaded<ExplorerResult>> => {
  const [list, applications] = await Promise.all([
    settle(fetchTraceList(filters)),
    settle(fetchApplications()),
  ]);
  if (list === "expired" || applications === "expired") return { expired: true };
  return { expired: false, result: { list, applications } };
};

export const loadTraceDetail = async (traceId: string): Promise<Loaded<LoadResult<TraceDetail>>> => {
  const detail = await settle(fetchTraceDetail(traceId));
  if (detail === "expired") return { expired: true };
  return { expired: false, result: detail };
};

export const ERROR_COPY: Record<ViewErrorKind, { title: string; message: string }> = {
  unavailable: {
    title: "Trace data could not be loaded",
    message: "The TrustOps API did not respond. Your filters are kept. Try again in a moment.",
  },
  malformed: {
    title: "Trace data could not be read",
    message: "The TrustOps API answered with data this page cannot show. Try again, and report it if it continues.",
  },
  denied: {
    title: "This account cannot open trace data",
    message: "Ask an Administrator to review your role.",
  },
  "not-found": {
    title: "Trace not found",
    message: "It may have been removed, or the link may be incomplete.",
  },
};
