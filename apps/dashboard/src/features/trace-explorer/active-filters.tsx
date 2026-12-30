import Link from "next/link";
import {
  FILTER_KEYS,
  FILTER_LABELS,
  hasActiveFilters,
  tracesHref,
  withoutFilter,
  type TraceFilters,
} from "./filters";

/** Active values appear as chips, each removable, plus Clear all filters. */
export const ActiveFilters = ({ filters }: { filters: TraceFilters }) => {
  if (!hasActiveFilters(filters)) return null;
  return (
    <div className="chip-row" role="group" aria-label="Active filters">
      <ul className="chip-list">
        {FILTER_KEYS.filter((key) => filters[key]).map((key) => (
          <li key={key} className="chip">
            <span className="chip__text">
              {FILTER_LABELS[key]}: {filters[key]}
            </span>
            <Link
              className="chip__remove"
              href={tracesHref(withoutFilter(filters, key))}
              aria-label={`Remove ${FILTER_LABELS[key]} filter`}
            >
              <span aria-hidden="true">×</span>
            </Link>
          </li>
        ))}
      </ul>
      <Link className="link-action" href="/traces">
        Clear all filters
      </Link>
    </div>
  );
};
