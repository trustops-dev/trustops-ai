"use client";

/** Last-resort boundary for an unexpected render failure. Known API failures have their own states. */
export default function TracesError({ reset }: { error: Error; reset: () => void }) {
  return (
    <section className="region-state region-state--error" role="alert" aria-labelledby="unexpected-title">
      <h2 id="unexpected-title">This page could not be shown</h2>
      <p>Something unexpected stopped the page from loading. Your filters are kept in the address.</p>
      <button type="button" className="button" onClick={reset}>
        Retry
      </button>
    </section>
  );
}
