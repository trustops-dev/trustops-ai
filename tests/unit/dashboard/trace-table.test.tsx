import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { TraceTable } from "../../../apps/dashboard/src/features/trace-explorer/trace-table";
import { makeSummary } from "./helpers/trace-fixtures";

const filters = { application: "procurement-agent", to: "2026-10-17", page: 2 };

describe("TraceTable", () => {
  test("shows one row per trace with its application, version, time, mode, outcome, run and evidence", () => {
    render(<TraceTable rows={[makeSummary()]} filters={{ page: 1 }} />);
    const row = screen.getByRole("row", { name: /tr_unit_01/ });

    expect(within(row).getByRole("link", { name: "tr_unit_01" })).toBeInTheDocument();
    expect(row).toHaveTextContent("procurement-agent");
    expect(row).toHaveTextContent("git:56adf262");
    expect(row).toHaveTextContent("18 Oct 2026, 09:00:00 UTC");
    expect(row).toHaveTextContent("2.50 s");
    expect(row).toHaveTextContent("Live runtime");
    expect(row).toHaveTextContent("Outcome:PO created");
    expect(row).toHaveTextContent("Run:Completed");
    expect(row).toHaveTextContent("Evidence:Complete");
    expect(row).toHaveTextContent("38 events");
  });

  test("labels every column header and exposes the table to assistive technology", () => {
    render(<TraceTable rows={[makeSummary()]} filters={{ page: 1 }} />);
    const headers = screen.getAllByRole("columnheader").map((header) => header.textContent);
    expect(headers).toEqual(["Trace", "Application", "Version", "Started", "Mode", "Outcome", "Run", "Evidence"]);
    expect(screen.getByRole("table", { name: "Ingested traces, newest first" })).toBeInTheDocument();
  });

  test("each trace link carries the explorer's filters so the user can come back to them", () => {
    render(<TraceTable rows={[makeSummary()]} filters={filters} />);
    const href = screen.getByRole("link", { name: "tr_unit_01" }).getAttribute("href");
    expect(href).toBe(`/traces/tr_unit_01?back=${encodeURIComponent("application=procurement-agent&to=2026-10-17&page=2")}`);
  });

  test("a missing value shows Unavailable, never a blank cell or a zero", () => {
    const sparse = makeSummary({
      application_version: undefined,
      total_latency_ms: undefined,
      ingestion_mode: undefined,
      application_outcome: undefined,
      evidence_completeness: undefined,
      event_count: undefined,
    });
    render(<TraceTable rows={[sparse]} filters={{ page: 1 }} />);
    const row = screen.getByRole("row", { name: /tr_unit_01/ });

    // Version, Mode, Outcome and Evidence are all unavailable.
    expect(within(row).getAllByRole("img", { name: /Unavailable/ })).toHaveLength(4);
    expect(row).not.toHaveTextContent("0 ms");
    expect(row).not.toHaveTextContent("0 events");
  });

  test("an incomplete trace carries the Missing evidence signature", () => {
    render(<TraceTable rows={[makeSummary({ evidence_completeness: "INCOMPLETE" })]} filters={{ page: 1 }} />);
    expect(screen.getByRole("img", { name: /Missing evidence/ })).toBeInTheDocument();
  });

  test("an inconclusive trace is stated in text and is not drawn as a pass", () => {
    render(<TraceTable rows={[makeSummary({ evidence_completeness: "INCONCLUSIVE" })]} filters={{ page: 1 }} />);
    const row = screen.getByRole("row", { name: /tr_unit_01/ });
    expect(row).toHaveTextContent("Evidence:Inconclusive");
    expect(within(row).queryByRole("img", { name: /pass/i })).not.toBeInTheDocument();
  });

  test("the run status is a plain text tag with a scope label, not a decision badge", () => {
    render(<TraceTable rows={[makeSummary({ execution_status: "HALTED_POLICY_BLOCK" })]} filters={{ page: 1 }} />);
    const row = screen.getByRole("row", { name: /tr_unit_01/ });
    expect(row).toHaveTextContent("Run:Halted policy block");
    expect(within(row).queryByRole("img")).not.toBeInTheDocument();
  });

  test("renders a table with no rows without crashing", () => {
    render(<TraceTable rows={[]} filters={{ page: 1 }} />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.queryAllByRole("row")).toHaveLength(1); // header only
  });
});
