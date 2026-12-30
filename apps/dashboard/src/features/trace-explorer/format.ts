/** Display formatting. All times are UTC so the same trace reads the same everywhere. */

const dateTimeFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  year: "numeric",
  month: "short",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

export const formatTimestamp = (iso: string | null): string | null => {
  if (!iso) return null;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return null;
  return `${dateTimeFormat.format(parsed)} UTC`;
};

/** Latency is a measurement. Unknown stays unknown and is never shown as 0. */
export const formatLatency = (milliseconds: number | null): string | null => {
  if (milliseconds === null) return null;
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  return `${(milliseconds / 1000).toFixed(2)} s`;
};

const ACRONYMS = new Set(["po", "rag", "id", "api", "url", "kb", "sku"]);

/** SCREAMING_SNAKE enum values become sentence-case text; the raw value stays in the data. */
export const humanizeEnum = (value: string): string => {
  const words = value
    .toLowerCase()
    .replace(/[_-]+/g, " ")
    .trim()
    .split(" ")
    .map((word) => (ACRONYMS.has(word) ? word.toUpperCase() : word));
  const sentence = words.join(" ");
  return sentence.charAt(0).toUpperCase() + sentence.slice(1);
};

/** Shorten a long version identifier such as git:<40 hex> for table cells. */
export const shortVersion = (version: string): string => {
  const match = /^(git:)([0-9a-f]{12,})$/i.exec(version);
  return match ? `${match[1]}${match[2].slice(0, 8)}` : version;
};
