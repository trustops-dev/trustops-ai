/** Safe readers for the heterogeneous event `attributes` objects. Absent or mistyped means null. */

export type Attrs = Record<string, unknown>;

export const isRecord = (value: unknown): value is Attrs =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export const str = (value: unknown): string | null =>
  typeof value === "string" && value.length > 0 ? value : null;

export const num = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

export const bool = (value: unknown): boolean | null => (typeof value === "boolean" ? value : null);

export const rec = (value: unknown): Attrs | null => (isRecord(value) ? value : null);

export const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

export const records = (value: unknown): Attrs[] => list(value).filter(isRecord);

export const strings = (value: unknown): string[] =>
  list(value).filter((item): item is string => typeof item === "string");

/** Top-level scalar attributes, for event types the dashboard has no dedicated view for. */
export const scalarEntries = (attributes: Attrs): Array<[string, string]> =>
  Object.entries(attributes).flatMap(([key, value]): Array<[string, string]> => {
    if (typeof value === "string" && value.length > 0) return [[key, value]];
    if (typeof value === "number" || typeof value === "boolean") return [[key, String(value)]];
    return [];
  });
