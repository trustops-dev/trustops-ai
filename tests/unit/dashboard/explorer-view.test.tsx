import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import type { ExplorerResult } from "../../../apps/dashboard/src/features/trace-explorer/load";
import { TraceExplorerView } from "../../../apps/dashboard/src/features/trace-explorer/trace-explorer-view";
import type { TraceListPage } from "../../../apps/dashboard/src/types/traces";
import { makeSummary } from "./helpers/trace-fixtures";

const okApplications: ExplorerResult["applications"] = {
  status: "ok",
  data: [{ applicationId: "procurement-agent", applicationType: "agent", displayName: "procurement-agent", versions: ["git:aaa"] }],
};

const listPage = (overrides: Partial<TraceListPage> = {}): ExplorerResult["list"] => ({
  status: "ok",
  data: { rows: [makeSummary()], page: 1, pageSize: 25, total: 1, skippedRows: 0, ...overrides },
});

const renderView = (result: ExplorerResult, filters = { page: 1 } as Parameters<typeof TraceExplorerView>[0]["filters"]) =>
  render(<TraceExplorerView filters={filters} result={result} />);

describe("TraceExplorerView states", () => {
  test("shows the filter bar, the table and the position in the results", () => {
    renderView({ list: listPage({ total: 31, pageSize: 25, rows: [makeSummary()] }), applications: okApplications });
    expect(screen.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeInTheDocument();
    expect(screen.getByRole("search", { name: "Filter traces" })).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText(/Page 1 of 2/)).toBeInTheDocument();
    expect(screen.getByText(/Showing 1–1 of 31/)).toBeInTheDocument();
  });

  test("first use with no traces explains what belongs here and offers a next step", () => {
    renderView({ list: listPage({ rows: [], total: 0 }), applications: okApplications });
    expect(screen.getByRole("heading", { name: "No traces yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Connect an application" })).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  test("a filter that matches nothing is told apart from first use and offers Clear all filters", () => {
    renderView({ list: listPage({ rows: [], total: 0 }), applications: okApplications }, { application: "procurement-agent", page: 1 });
    expect(screen.getByRole("heading", { name: "No traces match your filters" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Clear all filters" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: "No traces yet" })).not.toBeInTheDocument();
  });

  test("active filters appear as removable chips", () => {
    renderView(
      { list: listPage(), applications: okApplications },
      { application: "procurement-agent", from: "2026-10-01", page: 1 },
    );
    expect(screen.getByText("Application: procurement-agent")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Remove From filter" })).toHaveAttribute("href", "/traces?application=procurement-agent");
  });

  test("an API failure shows an error with Retry and keeps the filters usable", () => {
    renderView({ list: { status: "error", error: "unavailable" }, applications: okApplications });
    expect(screen.getByRole("alert")).toHaveTextContent("Trace data could not be loaded");
    expect(screen.getByRole("link", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByRole("search", { name: "Filter traces" })).toBeInTheDocument();
  });

  test("an unreadable list shows its own message, and an access problem offers no pointless Retry", () => {
    const { unmount } = renderView({ list: { status: "error", error: "malformed" }, applications: okApplications });
    expect(screen.getByRole("alert")).toHaveTextContent("Trace data could not be read");
    unmount();

    renderView({ list: { status: "error", error: "denied" }, applications: okApplications });
    expect(screen.getByRole("alert")).toHaveTextContent("This account cannot open trace data");
    expect(screen.queryByRole("link", { name: "Retry" })).not.toBeInTheDocument();
  });

  test("rows the API returned incompletely are counted, and the rest still show", () => {
    renderView({ list: listPage({ skippedRows: 2, total: 3 }), applications: okApplications });
    expect(screen.getByRole("status")).toHaveTextContent("2 traces could not be shown because the API returned incomplete data.");
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  test("a single skipped row uses the singular", () => {
    renderView({ list: listPage({ skippedRows: 1, total: 2 }), applications: okApplications });
    expect(screen.getByRole("status")).toHaveTextContent("1 trace could not be shown because the API returned incomplete data.");
  });

  test("a page where every row was unreadable is an error, not an empty table", () => {
    renderView({ list: listPage({ rows: [], skippedRows: 3, total: 3 }), applications: okApplications });
    expect(screen.getByRole("alert")).toHaveTextContent("Trace data could not be read");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  test("a page past the last page links back to the last page", () => {
    renderView({ list: listPage({ rows: [], page: 9, total: 31 }), applications: okApplications }, { page: 9 });
    expect(screen.getByRole("heading", { name: "That page is past the last trace" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open page 2" })).toHaveAttribute("href", "/traces?page=2");
  });

  test("losing the application list does not hide the table", () => {
    renderView({ list: listPage(), applications: { status: "error", error: "unavailable" } });
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("search", { name: "Filter traces" })).toHaveTextContent("choices are unavailable");
  });

  test("Previous is disabled on the first page and Next on the last", () => {
    renderView({ list: listPage({ total: 26, page: 1, pageSize: 25 }), applications: okApplications });
    expect(screen.getByText("Previous")).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("link", { name: "Next" })).toHaveAttribute("href", "/traces?page=2");
  });
});
