import type { Metadata } from "next";
import { redirect } from "next/navigation";
import {
  hasNonCanonicalParams,
  parseFilters,
  tracesHref,
  type RawSearchParams,
} from "../../features/trace-explorer/filters";
import { loadExplorer } from "../../features/trace-explorer/load";
import { TraceExplorerView } from "../../features/trace-explorer/trace-explorer-view";
import { expiredSessionPath } from "../../lib/session-redirect";

export const metadata: Metadata = { title: "Trace Explorer · TrustOps AI" };

export default async function TracesPage({ searchParams }: { searchParams: Promise<RawSearchParams> }) {
  const params = await searchParams;
  const filters = parseFilters(params);

  // The filter form submits every field, including empty ones. Drop them from the address.
  if (hasNonCanonicalParams(params, filters)) redirect(tracesHref(filters));

  const loaded = await loadExplorer(filters);
  if (loaded.expired) redirect(expiredSessionPath(tracesHref(filters)));

  return <TraceExplorerView filters={filters} result={loaded.result} />;
}
