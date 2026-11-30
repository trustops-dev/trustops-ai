/**
 * Status signatures from docs/architecture/dashboard/status-vocabulary.md.
 * A signature is a text label, a glyph, an outline and a fill. Colour is an extra
 * cue and never the only one. Glyphs are decorative and hidden from assistive
 * technology; the accessible name is the screen-reader text.
 */

export type Outline = "solid" | "double" | "heavy" | "dashed" | "dotted" | "none";
export type Fill = "none" | "light" | "hatch" | "solid";

export type StatusSignature = {
  key: string;
  /** Scope label shown with the value so BLOCK under different scopes is never ambiguous. */
  scope: string;
  label: string;
  glyph: string;
  outline: Outline;
  fill: Fill;
  screenReaderText: string;
};

/**
 * The four tool-action states the Trace Detail timeline must tell apart (US-37).
 * Blocked reuses the vocabulary's pre-tool BLOCK signature. Proposed, Failed and
 * Succeeded are defined here because the vocabulary names them without a glyph.
 */
export const ACTION_SIGNATURES = {
  proposed: {
    key: "proposed",
    scope: "Action",
    label: "Proposed",
    glyph: "◇",
    outline: "dotted",
    fill: "none",
    screenReaderText: "Action: proposed. The model asked for this tool call. Later events show whether it ran",
  },
  blocked: {
    key: "blocked",
    scope: "Action",
    label: "Blocked",
    glyph: "⊣",
    outline: "heavy",
    fill: "none",
    screenReaderText: "Action: blocked. A policy or guard stopped the proposed action. The event itself shows whether any tool ran",
  },
  failed: {
    key: "failed",
    scope: "Action",
    label: "Failed",
    glyph: "✖",
    outline: "solid",
    fill: "hatch",
    screenReaderText: "Action: failed. The tool ran and returned an error",
  },
  succeeded: {
    key: "succeeded",
    scope: "Action",
    label: "Succeeded",
    glyph: "●",
    outline: "solid",
    fill: "light",
    screenReaderText: "Action: succeeded. The tool ran and returned a result",
  },
} as const satisfies Record<string, StatusSignature>;

export type ActionState = keyof typeof ACTION_SIGNATURES;

/** Absence states: exactly one of these is shown when a value is missing (never a blank or 0). */
export const ABSENCE_SIGNATURES = {
  unavailable: {
    key: "unavailable",
    scope: "Status",
    label: "Unavailable",
    glyph: "?",
    outline: "dotted",
    fill: "none",
    screenReaderText: "Unavailable. The source did not supply it",
  },
  missingEvidence: {
    key: "missing-evidence",
    scope: "Status",
    label: "Missing evidence",
    glyph: "✕",
    outline: "dotted",
    fill: "hatch",
    screenReaderText: "Missing evidence. An expected event was not received",
  },
  notApplicable: {
    key: "not-applicable",
    scope: "Status",
    label: "Not applicable",
    glyph: "⊘",
    outline: "none",
    fill: "none",
    screenReaderText: "Not applicable. This does not apply here",
  },
  awaitingResult: {
    key: "awaiting-result",
    scope: "Status",
    label: "Awaiting result",
    glyph: "◔",
    outline: "solid",
    fill: "none",
    screenReaderText: "Awaiting result. It has not been produced yet",
  },
  redacted: {
    key: "redacted",
    scope: "Status",
    label: "Redacted",
    glyph: "▒",
    outline: "none",
    fill: "solid",
    screenReaderText: "Redacted. Withheld on purpose",
  },
} as const satisfies Record<string, StatusSignature>;

/** Pre-tool verdicts keep their own glyphs so a verdict is never read as an outcome. */
export const VERDICT_SIGNATURES = {
  allow: {
    key: "pre-tool-allow",
    scope: "Pre-tool",
    label: "Allow",
    glyph: "▶",
    outline: "solid",
    fill: "none",
    screenReaderText: "Pre-tool verdict: allow. The action could be dispatched",
  },
  block: {
    key: "pre-tool-block",
    scope: "Pre-tool",
    label: "Block",
    glyph: "⊣",
    outline: "heavy",
    fill: "none",
    screenReaderText: "Pre-tool verdict: block. The action was not dispatched",
  },
  notExecuted: {
    key: "not-executed",
    scope: "Dispatch",
    label: "Not executed",
    glyph: "∅",
    outline: "dashed",
    fill: "none",
    screenReaderText: "Dispatch: not executed. No tool ran",
  },
} as const satisfies Record<string, StatusSignature>;

export type StatusBadgeProps = {
  signature: StatusSignature;
  /** Optional reason shown beside the badge, for absence states that carry one. */
  detail?: string;
};

export const StatusBadge = ({ signature, detail }: StatusBadgeProps) => (
  <span className="status-badge-group">
    <span
      className="status-badge"
      role="img"
      aria-label={signature.screenReaderText}
      data-signature={signature.key}
      data-outline={signature.outline}
      data-fill={signature.fill}
    >
      <span className="status-badge__glyph" aria-hidden="true">
        {signature.glyph}
      </span>
      <span className="status-badge__scope" aria-hidden="true">
        {signature.scope}
      </span>
      <span className="status-badge__label" aria-hidden="true">
        {signature.label}
      </span>
    </span>
    {detail ? <span className="status-badge__detail">{detail}</span> : null}
  </span>
);

/**
 * Outcome, Run and Evidence values are plain text tags with no glyph, so they cannot
 * be mistaken for a machine decision badge (status-vocabulary.md, rule 1).
 */
export const TextTag = ({ scope, value }: { scope: string; value: string }) => (
  <span className="text-tag">
    <span className="text-tag__scope">{scope}:</span>
    <span className="text-tag__value">{value}</span>
  </span>
);
