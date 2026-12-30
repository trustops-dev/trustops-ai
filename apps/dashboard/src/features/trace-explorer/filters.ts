/**
 * Trace Explorer filter state. It lives in the URL (information-architecture.md,
 * "URL state"), so a filtered view can be shared or bookmarked and returning from
 * Trace Detail restores it. Parsing is lenient: an invalid value is dropped
 * rather than failing the page.
 */

export type TraceFilters = {
  application?: string;
  version?: string;
  /** Inclusive start date, YYYY-MM-DD (UTC). */
  from?: string;
  /** Inclusive end date, YYYY-MM-DD (UTC). */
  to?: string;
  page: number;
};

export type RawSearchParams = Record<string, string | string[] | undefined>;

export type FilterKey = "application" | "version" | "from" | "to";

export const FILTER_KEYS: readonly FilterKey[] = ["application", "version", "from", "to"];

const MAX_VALUE_LENGTH = 200;
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

const firstValue = (value: string | string[] | undefined): string | undefined =>
  Array.isArray(value) ? value[0] : value;

const cleanText = (value: string | string[] | undefined): string | undefined => {
  const text = firstValue(value)?.trim();
  return text && text.length <= MAX_VALUE_LENGTH ? text : undefined;
};

/** A real calendar date, not just four-two-two digits. */
export const isCalendarDate = (value: string): boolean => {
  if (!DATE_PATTERN.test(value)) return false;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(value);
};

const cleanDate = (value: string | string[] | undefined): string | undefined => {
  const text = cleanText(value);
  return text && isCalendarDate(text) ? text : undefined;
};

const cleanPage = (value: string | string[] | undefined): number => {
  const parsed = Number.parseInt(firstValue(value) ?? "", 10);
  return Number.isInteger(parsed) && parsed >= 1 ? parsed : 1;
};

export const parseFilters = (params: RawSearchParams): TraceFilters => {
  let from = cleanDate(params.from);
  let to = cleanDate(params.to);
  // An inverted range can never match; swapping keeps the page useful and the URL honest.
  if (from && to && from > to) [from, to] = [to, from];
  return {
    application: cleanText(params.application),
    version: cleanText(params.version),
    from,
    to,
    page: cleanPage(params.page),
  };
};

/**
 * True when the address carries parameters that parsing dropped or that are defaults:
 * empty values from an unfilled form field, an invalid date, or `page=1`. The page then
 * redirects to the canonical address so a shared or bookmarked URL is always clean.
 */
export const hasNonCanonicalParams = (params: RawSearchParams, filters: TraceFilters): boolean =>
  FILTER_KEYS.some((key) => params[key] !== undefined && filters[key] === undefined) ||
  (params.page !== undefined && filters.page === 1);

/** Build a query string for /traces. Page 1 is the default and stays out of the URL. */
export const serializeFilters = (filters: Partial<TraceFilters>): string => {
  const query = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = filters[key];
    if (value) query.set(key, value);
  }
  if (filters.page && filters.page > 1) query.set("page", String(filters.page));
  return query.toString();
};

export const tracesHref = (filters: Partial<TraceFilters>): string => {
  const query = serializeFilters(filters);
  return query ? `/traces?${query}` : "/traces";
};

export const hasActiveFilters = (filters: TraceFilters): boolean =>
  FILTER_KEYS.some((key) => Boolean(filters[key]));

export const withoutFilter = (filters: TraceFilters, key: FilterKey): TraceFilters => {
  const next: TraceFilters = { ...filters, page: 1 };
  delete next[key];
  // A version belongs to one application, so removing the application removes the version too.
  if (key === "application") delete next.version;
  return next;
};

export const FILTER_LABELS: Record<FilterKey, string> = {
  application: "Application",
  version: "Version",
  from: "From",
  to: "To",
};

/**
 * The `back` parameter on a Trace Detail link carries the explorer's query string.
 * It is re-parsed and re-serialized, so only known filter keys survive.
 */
export const backQueryFrom = (filters: TraceFilters): string => serializeFilters(filters);

export const filtersFromBackQuery = (back: string | string[] | undefined): TraceFilters => {
  const text = firstValue(back) ?? "";
  const params = new URLSearchParams(text.slice(0, 1000));
  const record: RawSearchParams = {};
  for (const [key, value] of params.entries()) record[key] = value;
  return parseFilters(record);
};

export const traceDetailHref = (traceId: string, filters: TraceFilters): string => {
  const back = backQueryFrom(filters);
  const base = `/traces/${encodeURIComponent(traceId)}`;
  return back ? `${base}?back=${encodeURIComponent(back)}` : base;
};
