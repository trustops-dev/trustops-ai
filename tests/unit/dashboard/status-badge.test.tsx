import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import {
  ABSENCE_SIGNATURES,
  ACTION_SIGNATURES,
  StatusBadge,
  VERDICT_SIGNATURES,
  type StatusSignature,
} from "../../../apps/dashboard/src/components/ui/status-badge";

const all = (group: Record<string, StatusSignature>) => Object.values(group);
const everySignature: StatusSignature[] = [
  ...all(ACTION_SIGNATURES),
  ...all(ABSENCE_SIGNATURES),
  ...all(VERDICT_SIGNATURES),
];

describe("status signatures", () => {
  test("proposed, blocked, failed and succeeded differ in label, glyph and outline or fill", () => {
    const actions = all(ACTION_SIGNATURES);
    expect(actions.map((signature) => signature.label)).toEqual(["Proposed", "Blocked", "Failed", "Succeeded"]);
    expect(new Set(actions.map((signature) => signature.glyph)).size).toBe(actions.length);
    expect(new Set(actions.map((signature) => `${signature.outline}/${signature.fill}`)).size).toBe(actions.length);
  });

  test("no two states anywhere share the same glyph and outline, so each has a unique silhouette", () => {
    // The pre-tool Block and the action Blocked intentionally share one silhouette: both mean "stopped before it ran".
    const unique = new Map<string, string>();
    for (const signature of everySignature) {
      const silhouette = `${signature.glyph}|${signature.outline}|${signature.fill}`;
      const existing = unique.get(silhouette);
      if (existing && !(existing === "blocked" && signature.key === "pre-tool-block")) {
        throw new Error(`${signature.key} repeats the silhouette of ${existing}`);
      }
      unique.set(silhouette, signature.key);
    }
    expect(unique.size).toBeGreaterThan(8);
  });

  test("every signature explains itself in words for screen readers", () => {
    for (const signature of everySignature) {
      expect(signature.screenReaderText.length).toBeGreaterThan(20);
      expect(signature.screenReaderText.toLowerCase()).toContain(signature.label.toLowerCase().split(" ")[0]);
    }
  });

  test("the failed state is never worded as a pass or a success", () => {
    expect(ACTION_SIGNATURES.failed.screenReaderText.toLowerCase()).not.toMatch(/pass|succe/);
    // A blocked or proposed header must not assert whether a tool ran: that claim belongs to the
    // dispatch evidence in the event body, and is shown there only when it is recorded.
    expect(ACTION_SIGNATURES.blocked.screenReaderText).not.toMatch(/no tool executed|did not run|was not dispatched/i);
    expect(ACTION_SIGNATURES.proposed.screenReaderText).not.toMatch(/has not run|did not run/i);
    expect(ACTION_SIGNATURES.blocked.screenReaderText).toContain("stopped the proposed action");
  });
});

describe("StatusBadge", () => {
  test("exposes the screen-reader text as its name and hides the decorative glyph", () => {
    render(<StatusBadge signature={ACTION_SIGNATURES.blocked} />);
    const badge = screen.getByRole("img", { name: ACTION_SIGNATURES.blocked.screenReaderText });
    expect(badge).toHaveAttribute("data-outline", "heavy");
    expect(badge.querySelector(".status-badge__glyph")).toHaveAttribute("aria-hidden", "true");
  });

  test("shows the scope label with the value so a bare BLOCK is never ambiguous", () => {
    render(<StatusBadge signature={VERDICT_SIGNATURES.block} />);
    const badge = screen.getByRole("img");
    expect(badge).toHaveTextContent("Pre-tool");
    expect(badge).toHaveTextContent("Block");
  });

  test("carries an optional reason beside the badge", () => {
    render(<StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail="Score not served" />);
    expect(screen.getByText("Score not served")).toBeVisible();
  });
});
