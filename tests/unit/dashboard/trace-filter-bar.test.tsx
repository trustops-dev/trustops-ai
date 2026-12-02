import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { TraceFilterBar } from "../../../apps/dashboard/src/features/trace-explorer/trace-filter-bar";
import type { ApplicationOption } from "../../../apps/dashboard/src/types/traces";

const applications: ApplicationOption[] = [
  { applicationId: "procurement-agent", applicationType: "agent", displayName: "Procurement agent", versions: ["git:aaa", "git:bbb"] },
  { applicationId: "enterprise-rag", applicationType: "rag", displayName: "Enterprise RAG", versions: ["git:ccc"] },
];

const optionLabels = (select: HTMLElement) =>
  within(select)
    .getAllByRole("option")
    .map((option) => option.textContent);

describe("TraceFilterBar", () => {
  test("is a GET form to /traces, so the URL carries the filter state", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    const form = screen.getByRole("search", { name: "Filter traces" });
    expect(form).toHaveAttribute("method", "get");
    expect(form).toHaveAttribute("action", "/traces");
  });

  test("offers every application and labels each field visibly", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    expect(optionLabels(screen.getByLabelText("Application"))).toEqual(["All applications", "Procurement agent", "Enterprise RAG"]);
    expect(screen.getByLabelText("Version")).toBeInTheDocument();
    expect(screen.getByLabelText("From")).toHaveAttribute("type", "date");
    expect(screen.getByLabelText("To")).toHaveAttribute("type", "date");
    expect(screen.getByRole("button", { name: "Apply filters" })).toBeInTheDocument();
  });

  test("lists every version until an application is chosen, then only that application's versions", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    expect(optionLabels(screen.getByLabelText("Version"))).toEqual(["All versions", "git:aaa", "git:bbb", "git:ccc"]);

    fireEvent.change(screen.getByLabelText("Application"), { target: { value: "enterprise-rag" } });
    expect(optionLabels(screen.getByLabelText("Version"))).toEqual(["All versions", "git:ccc"]);
  });

  test("reflects the filters already in the URL", () => {
    render(
      <TraceFilterBar
        filters={{ application: "enterprise-rag", version: "git:ccc", from: "2026-10-01", to: "2026-10-31", page: 1 }}
        applications={applications}
      />,
    );
    expect(screen.getByLabelText("Application")).toHaveValue("enterprise-rag");
    expect(screen.getByLabelText("Version")).toHaveValue("git:ccc");
    expect(screen.getByLabelText("From")).toHaveValue("2026-10-01");
    expect(screen.getByLabelText("To")).toHaveValue("2026-10-31");
  });

  test("keeps a filter value that is not in the choices, so the form never contradicts the URL", () => {
    render(<TraceFilterBar filters={{ application: "retired-app", page: 1 }} applications={applications} />);
    expect(screen.getByLabelText("Application")).toHaveValue("retired-app");
  });

  test("falls back to typed fields, and says so, when the choices could not be loaded", () => {
    render(<TraceFilterBar filters={{ application: "enterprise-rag", page: 1 }} applications={null} />);
    expect(screen.getByRole("status")).toHaveTextContent("Application and version choices are unavailable");
    expect(screen.getByLabelText("Application")).toHaveValue("enterprise-rag");
    expect(screen.getByLabelText("Application").tagName).toBe("INPUT");
    expect(screen.getByLabelText("Version").tagName).toBe("INPUT");
  });

  test("explains an inverted date range and does not submit it", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-10-19" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-10-18" } });

    const proceeded = fireEvent.submit(screen.getByRole("search", { name: "Filter traces" }));

    expect(proceeded).toBe(false);
    expect(screen.getByText("From must be on or before To.")).toBeVisible();
    expect(screen.getByLabelText("To")).toHaveAttribute("aria-invalid", "true");
  });

  test("clears the range error as soon as a date changes", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-10-19" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-10-18" } });
    fireEvent.blur(screen.getByLabelText("To"));
    expect(screen.getByText("From must be on or before To.")).toBeVisible();

    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-10-20" } });
    expect(screen.queryByText("From must be on or before To.")).not.toBeInTheDocument();
  });

  test("submits a valid range", () => {
    render(<TraceFilterBar filters={{ page: 1 }} applications={applications} />);
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-10-18" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-10-18" } });
    expect(fireEvent.submit(screen.getByRole("search", { name: "Filter traces" }))).toBe(true);
  });
});
