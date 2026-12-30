import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { TraceDetailView } from "../../../features/trace-explorer/detail/trace-detail-view";
import { filtersFromBackQuery, tracesHref } from "../../../features/trace-explorer/filters";
import { loadTraceDetail } from "../../../features/trace-explorer/load";
import { RegionError } from "../../../features/trace-explorer/trace-states";
import { expiredSessionPath } from "../../../lib/session-redirect";

type TraceDetailPageProps = {
  params: Promise<{ traceId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

/** A malformed percent sequence in the address must not turn into a server error. */
const readTraceId = (raw: string): string => {
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
};

export const generateMetadata = async ({ params }: TraceDetailPageProps): Promise<Metadata> => {
  const { traceId } = await params;
  return { title: `${readTraceId(traceId)} · Trace Detail · TrustOps AI` };
};

export default async function TraceDetailPage({ params, searchParams }: TraceDetailPageProps) {
  const [{ traceId: rawId }, query] = await Promise.all([params, searchParams]);
  const traceId = readTraceId(rawId);
  // The explorer's filters travel in `back`, so returning restores the list the user came from.
  const filters = filtersFromBackQuery(query.back);
  const detailPath = `/traces/${encodeURIComponent(traceId)}`;

  const loaded = await loadTraceDetail(traceId);
  if (loaded.expired) redirect(expiredSessionPath(detailPath));

  if (loaded.result.status === "error") {
    return (
      <>
        <RegionError kind={loaded.result.error} retryHref={detailPath} />
        <p>
          <Link className="link-action" href={tracesHref(filters)}>
            Back to Trace Explorer
          </Link>
        </p>
      </>
    );
  }

  return <TraceDetailView trace={loaded.result.data} filters={filters} />;
}
