import type { ApplicationOption, TraceDetail, TraceListPage } from "../../types/traces";
import type { TraceFilters } from "../../features/trace-explorer/filters";
import { apiRequest } from "./client";
import { parseApplications, parseTraceDetail, parseTraceList } from "./parse";

export const TRACE_PAGE_SIZE = 25;

/** GET /v1/traces: live application, version and date filters with pagination. */
export const fetchTraceList = async (filters: TraceFilters): Promise<TraceListPage> => {
  const body = await apiRequest("/v1/traces", {
    resource: "The trace list",
    query: {
      application_id: filters.application,
      application_version: filters.version,
      started_from: filters.from,
      started_to: filters.to,
      page: filters.page,
      page_size: TRACE_PAGE_SIZE,
    },
  });
  return parseTraceList(body);
};

/** GET /v1/traces/{trace_id}: header, version snapshot and the ordered events. */
export const fetchTraceDetail = async (traceId: string): Promise<TraceDetail> => {
  const body = await apiRequest(`/v1/traces/${encodeURIComponent(traceId)}`, { resource: "The trace" });
  return parseTraceDetail(body);
};

/** GET /v1/applications: the application and version choices for the filter bar. */
export const fetchApplications = async (): Promise<ApplicationOption[]> => {
  const body = await apiRequest("/v1/applications", { resource: "The application list" });
  return parseApplications(body);
};
