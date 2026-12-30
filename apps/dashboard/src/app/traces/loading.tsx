/** A skeleton in the table's own footprint: no full-page spinner (status-vocabulary.md). */
export default function TracesLoading() {
  return (
    <div role="status" aria-live="polite" aria-busy="true">
      <span className="visually-hidden">Loading traces</span>
      <div className="skeleton skeleton--title" />
      <div className="skeleton skeleton--bar" />
      <div className="skeleton skeleton--table" />
    </div>
  );
}
