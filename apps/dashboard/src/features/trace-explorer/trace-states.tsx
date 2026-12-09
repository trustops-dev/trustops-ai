import Link from "next/link";
import { ERROR_COPY, type ViewErrorKind } from "./load";

/** Region states from status-vocabulary.md: error, empty and partial never leave a blank panel. */

export const RegionError = ({ kind, retryHref }: { kind: ViewErrorKind; retryHref: string }) => {
  const copy = ERROR_COPY[kind];
  return (
    <section className="region-state region-state--error" role="alert" aria-labelledby="region-error-title">
      <h2 id="region-error-title">{copy.title}</h2>
      <p>{copy.message}</p>
      {kind === "unavailable" || kind === "malformed" ? (
        <a className="button" href={retryHref}>
          Retry
        </a>
      ) : null}
    </section>
  );
};

export const FirstUseEmpty = () => (
  <section className="region-state" aria-labelledby="empty-title">
    <h2 id="empty-title">No traces yet</h2>
    <p>Connect an application to see every ingested trace here.</p>
    <Link className="button" href="/">
      Connect an application
    </Link>
  </section>
);

export const FilteredEmpty = ({ clearHref }: { clearHref: string }) => (
  <section className="region-state" aria-labelledby="filtered-empty-title">
    <h2 id="filtered-empty-title">No traces match your filters</h2>
    <p>Widen the date range or remove a filter to see more traces.</p>
    <Link className="button" href={clearHref}>
      Clear all filters
    </Link>
  </section>
);

export const PartialNotice = ({ skipped, noun }: { skipped: number; noun: string }) => (
  <p className="notice notice--warning" role="status">
    {skipped === 1
      ? `1 ${noun} could not be shown because the API returned incomplete data.`
      : `${skipped} ${noun}s could not be shown because the API returned incomplete data.`}
  </p>
);

export const PastTheEnd = ({ lastPageHref, lastPage }: { lastPageHref: string; lastPage: number }) => (
  <section className="region-state" aria-labelledby="past-end-title">
    <h2 id="past-end-title">That page is past the last trace</h2>
    <p>The results end on page {lastPage}.</p>
    <Link className="button" href={lastPageHref}>
      Open page {lastPage}
    </Link>
  </section>
);
