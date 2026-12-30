import type { TraceListPage } from "../../types/traces";
import { ActiveFilters } from "./active-filters";
import { hasActiveFilters, tracesHref, type TraceFilters } from "./filters";
import type { ExplorerResult } from "./load";
import { TraceFilterBar } from "./trace-filter-bar";
import { TracePagination, totalPagesFor } from "./trace-pagination";
import { FilteredEmpty, FirstUseEmpty, PartialNotice, PastTheEnd, RegionError } from "./trace-states";
import { TraceTable } from "./trace-table";

type TraceExplorerViewProps = {
  filters: TraceFilters;
  result: ExplorerResult;
};

/** SCR-TRX: filter bar, chips, table and pagination, each with an explicit state. */
export const TraceExplorerView = ({ filters, result }: TraceExplorerViewProps) => {
  const { list, applications } = result;
  const applicationOptions = applications.status === "ok" ? applications.data : null;
  const retryHref = tracesHref(filters);

  return (
    <>
      <header className="page-header">
        <h1>Trace Explorer</h1>
        <p>Every ingested trace. Filter to find the ones to investigate.</p>
      </header>

      <TraceFilterBar filters={filters} applications={applicationOptions} />
      <ActiveFilters filters={filters} />

      {list.status === "error" ? (
        <RegionError kind={list.error} retryHref={retryHref} />
      ) : (
        <TraceList filters={filters} page={list.data} />
      )}
    </>
  );
};

const TraceList = ({ filters, page }: { filters: TraceFilters; page: TraceListPage }) => {
  const lastPage = totalPagesFor(page.total, page.pageSize);

  if (page.total === 0 && page.rows.length === 0 && page.skippedRows === 0) {
    return hasActiveFilters(filters) ? <FilteredEmpty clearHref="/traces" /> : <FirstUseEmpty />;
  }

  if (page.rows.length === 0 && page.skippedRows === 0 && page.total > 0) {
    return <PastTheEnd lastPage={lastPage} lastPageHref={tracesHref({ ...filters, page: lastPage })} />;
  }

  return (
    <>
      {page.skippedRows > 0 ? <PartialNotice skipped={page.skippedRows} noun="trace" /> : null}
      {page.rows.length > 0 ? (
        <TraceTable rows={page.rows} filters={filters} />
      ) : (
        <RegionError kind="malformed" retryHref={tracesHref(filters)} />
      )}
      <TracePagination
        filters={filters}
        page={page.page}
        pageSize={page.pageSize}
        total={page.total}
        shown={page.rows.length + page.skippedRows}
      />
    </>
  );
};
