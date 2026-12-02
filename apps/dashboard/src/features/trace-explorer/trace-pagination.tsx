import Link from "next/link";
import { tracesHref, type TraceFilters } from "./filters";

type TracePaginationProps = {
  filters: TraceFilters;
  page: number;
  pageSize: number;
  total: number;
  shown: number;
};

export const totalPagesFor = (total: number, pageSize: number): number =>
  Math.max(1, Math.ceil(total / Math.max(pageSize, 1)));

export const TracePagination = ({ filters, page, pageSize, total, shown }: TracePaginationProps) => {
  const pages = totalPagesFor(total, pageSize);
  const first = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const last = total === 0 ? 0 : Math.min((page - 1) * pageSize + shown, total);

  return (
    <nav className="pagination" aria-label="Trace pages">
      <p className="pagination__summary">
        Page {page} of {pages}
        <span className="pagination__range">
          {" "}
          · Showing {first}–{last} of {total}
        </span>
      </p>
      <div className="pagination__actions">
        {page > 1 ? (
          <Link className="button" href={tracesHref({ ...filters, page: page - 1 })} rel="prev">
            Previous
          </Link>
        ) : (
          <span className="button button--disabled" aria-disabled="true">
            Previous
          </span>
        )}
        {page < pages ? (
          <Link className="button" href={tracesHref({ ...filters, page: page + 1 })} rel="next">
            Next
          </Link>
        ) : (
          <span className="button button--disabled" aria-disabled="true">
            Next
          </span>
        )}
      </div>
    </nav>
  );
};
