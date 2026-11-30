"use client";

import { useId, useState, type FormEvent } from "react";
import type { ApplicationOption } from "../../types/traces";
import type { TraceFilters } from "./filters";

type TraceFilterBarProps = {
  filters: TraceFilters;
  /** null when the application list could not be loaded; the bar falls back to free text. */
  applications: ApplicationOption[] | null;
};

const ensureOption = (values: string[], current: string | undefined): string[] =>
  current && !values.includes(current) ? [current, ...values] : values;

/**
 * The filter bar is a plain GET form, so the URL is the single source of truth:
 * a filtered view can be bookmarked, and the form works before the script loads.
 * Script only narrows the version choices to the selected application and checks
 * the date range on blur.
 */
export const TraceFilterBar = ({ filters, applications }: TraceFilterBarProps) => {
  const ids = useId();
  const [application, setApplication] = useState(filters.application ?? "");
  const [from, setFrom] = useState(filters.from ?? "");
  const [to, setTo] = useState(filters.to ?? "");
  const [rangeError, setRangeError] = useState<string | null>(null);

  const rangeMessage = (nextFrom: string, nextTo: string): string | null =>
    nextFrom && nextTo && nextFrom > nextTo ? "From must be on or before To." : null;

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    const message = rangeMessage(from, to);
    if (message) {
      event.preventDefault();
      setRangeError(message);
    }
  };

  const applicationIds = ensureOption(
    (applications ?? []).map((option) => option.applicationId),
    filters.application,
  );
  const versionsForSelection = (() => {
    const pool = applications ?? [];
    const scoped = application ? pool.filter((option) => option.applicationId === application) : pool;
    return ensureOption([...new Set(scoped.flatMap((option) => option.versions))], filters.version);
  })();
  const displayName = (applicationId: string): string =>
    applications?.find((option) => option.applicationId === applicationId)?.displayName ?? applicationId;

  return (
    <form
      className="filter-bar"
      method="get"
      action="/traces"
      role="search"
      aria-label="Filter traces"
      onSubmit={handleSubmit}
    >
      {applications === null ? (
        <p className="notice notice--warning filter-bar__notice" role="status">
          Application and version choices are unavailable, so type the exact values instead.
        </p>
      ) : null}

      <div className="field">
        <label htmlFor={`${ids}-application`}>Application</label>
        {applications === null ? (
          <input
            id={`${ids}-application`}
            name="application"
            type="text"
            defaultValue={filters.application ?? ""}
            onChange={(event) => setApplication(event.currentTarget.value)}
          />
        ) : (
          <select
            id={`${ids}-application`}
            name="application"
            value={application}
            onChange={(event) => setApplication(event.currentTarget.value)}
          >
            <option value="">All applications</option>
            {applicationIds.map((applicationId) => (
              <option key={applicationId} value={applicationId}>
                {displayName(applicationId)}
              </option>
            ))}
          </select>
        )}
      </div>

      <div className="field">
        <label htmlFor={`${ids}-version`}>Version</label>
        {applications === null ? (
          <input id={`${ids}-version`} name="version" type="text" defaultValue={filters.version ?? ""} />
        ) : (
          <select
            // Remount when the application changes so a version from another application is not kept.
            key={application}
            id={`${ids}-version`}
            name="version"
            defaultValue={versionsForSelection.includes(filters.version ?? "") ? (filters.version ?? "") : ""}
          >
            <option value="">All versions</option>
            {versionsForSelection.map((version) => (
              <option key={version} value={version}>
                {version}
              </option>
            ))}
          </select>
        )}
      </div>

      <div className="field">
        <label htmlFor={`${ids}-from`}>From</label>
        <input
          id={`${ids}-from`}
          name="from"
          type="date"
          value={from}
          onChange={(event) => {
            setFrom(event.currentTarget.value);
            setRangeError(null);
          }}
          onBlur={() => setRangeError(rangeMessage(from, to))}
        />
      </div>

      <div className="field">
        <label htmlFor={`${ids}-to`}>To</label>
        <input
          id={`${ids}-to`}
          name="to"
          type="date"
          value={to}
          aria-invalid={rangeError ? true : undefined}
          aria-describedby={rangeError ? `${ids}-range-error` : undefined}
          onChange={(event) => {
            setTo(event.currentTarget.value);
            setRangeError(null);
          }}
          onBlur={() => setRangeError(rangeMessage(from, to))}
        />
        {rangeError ? (
          <p id={`${ids}-range-error`} className="field__error">
            {rangeError}
          </p>
        ) : null}
      </div>

      <div className="filter-bar__actions">
        <button type="submit" className="button button--primary">
          Apply filters
        </button>
      </div>
    </form>
  );
};
