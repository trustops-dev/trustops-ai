import type { ReactNode } from "react";
import {
  ABSENCE_SIGNATURES,
  StatusBadge,
  TextTag,
  VERDICT_SIGNATURES,
} from "../../../components/ui/status-badge";
import type { TraceEvent } from "../../../types/traces";
import { humanizeEnum } from "../format";
import { SUPPRESSION_LAYERS } from "./action-state";
import { bool, num, rec, records, scalarEntries, str, strings, type Attrs } from "./attrs";

/**
 * One body per event type. Every value shown is a value the API served, with its unit
 * and meaning. A value that is absent shows the Unavailable state, never a blank or 0.
 * Procurement events and RAG events (retrieval, citations) share this one renderer set.
 */

type FactItem = [label: string, value: ReactNode | null];

const Unavailable = ({ reason }: { reason?: string }) => (
  <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail={reason} />
);

const Facts = ({ items }: { items: FactItem[] }) => (
  <dl className="facts">
    {items.map(([label, value]) => (
      <div key={label} className="facts__row">
        <dt>{label}</dt>
        <dd>{value ?? <Unavailable />}</dd>
      </div>
    ))}
  </dl>
);

const yesNo = (value: boolean | null): string | null => (value === null ? null : value ? "Yes" : "No");

const Quote = ({ text, label }: { text: string; label: string }) => (
  <figure className="quote">
    <figcaption>{label}</figcaption>
    <blockquote>{text}</blockquote>
  </figure>
);

type DetailProps = { attributes: Attrs; event: TraceEvent };

/* ------------------------------ RAG: retrieval ------------------------------ */

const scoreMeaning = (semantics: Attrs | null): string | null => {
  const metric = str(semantics?.metric_type);
  const direction = str(semantics?.score_direction);
  if (!metric) return null;
  const directionText =
    direction === "HIGHER_IS_MORE_RELEVANT"
      ? "higher is more relevant"
      : direction === "LOWER_IS_MORE_RELEVANT"
        ? "lower is more relevant"
        : null;
  return directionText ? `${humanizeEnum(metric)}, ${directionText}` : humanizeEnum(metric);
};

const RetrievalDetails = ({ attributes }: DetailProps) => {
  const documents = records(attributes.retrieved_documents);
  const sufficiency = rec(attributes.evidence_sufficiency);
  const meaning = scoreMeaning(rec(attributes.score_semantics));
  const missingFacets = strings(sufficiency?.missing_or_unsupported_facets);
  const query = str(attributes.effective_query) ?? str(attributes.query_text);
  const sufficiencyStatus = str(sufficiency?.sufficiency_status);

  return (
    <>
      <Facts
        items={[
          ["Query", query],
          ["Requested results (top k)", num(attributes.top_k_requested)?.toString() ?? null],
          ["Returned", num(attributes.returned_count)?.toString() ?? String(documents.length)],
          [
            "Evidence sufficiency",
            sufficiencyStatus ? <TextTag scope="Evidence" value={humanizeEnum(sufficiencyStatus)} /> : null,
          ],
          ["Rationale", str(sufficiency?.sufficiency_rationale)],
          ["Missing or unsupported facets", missingFacets.length > 0 ? missingFacets.join("; ") : "None"],
        ]}
      />
      {documents.length === 0 ? (
        <p className="event-note">
          <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail="No documents were recorded for this retrieval." />
        </p>
      ) : (
        <ol className="source-list" aria-label="Retrieved sources">
          {documents.map((document, index) => {
            const score = num(document.score);
            const included = bool(document.included_in_prompt);
            const metadata = rec(document.source_metadata);
            const snippet = str(document.exact_selected_text) ?? str(document.content_snippet);
            return (
              <li key={`${str(document.chunk_id) ?? index}`} className="source-list__item">
                <p className="source-list__title">
                  <span className="source-list__rank">Rank {num(document.rank) ?? index + 1}</span>
                  <strong>{str(metadata?.title) ?? str(document.doc_id) ?? "Untitled source"}</strong>
                  {included === null ? null : (
                    <TextTag scope="Prompt" value={included ? "Included" : "Not included"} />
                  )}
                </p>
                <p className="source-list__meta">
                  {str(document.doc_id) ?? "Unknown document"} · chunk {str(document.chunk_id) ?? "unknown"}
                  {str(document.doc_version) ? ` · version ${str(document.doc_version)}` : ""}
                </p>
                <p className="source-list__score">
                  {score === null ? (
                    <Unavailable reason="Score not served" />
                  ) : (
                    <>
                      Score <strong>{score.toFixed(2)}</strong>
                      {meaning ? <span className="source-list__unit"> ({meaning})</span> : null}
                    </>
                  )}
                </p>
                {snippet ? <Quote label="Source text" text={snippet} /> : null}
                {str(document.selection_or_exclusion_reason) ? (
                  <p className="source-list__reason">{str(document.selection_or_exclusion_reason)}</p>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </>
  );
};

/* ------------------------------ Model + response ------------------------------ */

const ModelCallDetails = ({ attributes }: DetailProps) => {
  const usage = rec(attributes.token_usage);
  const output = str(attributes.output_text);
  const refusal = str(attributes.refusal_reason);
  const status = str(attributes.execution_status);
  return (
    <>
      <Facts
        items={[
          ["Step purpose", str(attributes.step_purpose) ? humanizeEnum(str(attributes.step_purpose) as string) : null],
          [
            "Model",
            str(attributes.model_id)
              ? `${str(attributes.provider) ?? "Unknown provider"} · ${str(attributes.model_id)}`
              : null,
          ],
          ["Prompt template", str(attributes.prompt_template_id)],
          ["Status", status ? <TextTag scope="Run" value={humanizeEnum(status)} /> : null],
          [
            "Token usage",
            usage
              ? `${num(usage.input_tokens) ?? "?"} in · ${num(usage.output_tokens) ?? "?"} out`
              : null,
          ],
          ["Refusal", refusal],
        ]}
      />
      {output ? <Quote label="Model output" text={output} /> : null}
    </>
  );
};

const FinalResponseDetails = ({ attributes }: DetailProps) => {
  const delivered = str(attributes.delivered_response_text) ?? str(attributes.response_text);
  const generated = str(attributes.raw_model_candidate_text);
  const modification = str(attributes.runtime_modification_status);
  const mode = str(attributes.response_mode);
  const abstention = rec(attributes.abstention_details);
  const isAbstention = bool(attributes.is_abstention);
  const citations = records(attributes.visible_citations);
  const claimedActions = records(attributes.claimed_actions);
  const showGenerated = generated !== null && generated !== delivered;

  return (
    <>
      <Facts
        items={[
          ["Response mode", mode ? <TextTag scope="Response" value={humanizeEnum(mode)} /> : null],
          ["Abstained", yesNo(isAbstention)],
          ["Runtime change", modification ? humanizeEnum(modification) : null],
          ["Reason for change", str(attributes.runtime_correction_or_suppression_reason) ?? "None recorded"],
        ]}
      />
      {isAbstention && abstention ? (
        <p className="event-note">{str(abstention.reason) ?? str(abstention.abstention_reason) ?? "The application abstained."}</p>
      ) : null}
      {delivered ? <Quote label="Delivered to the user" text={delivered} /> : null}
      {showGenerated ? <Quote label="Generated by the model (not shown)" text={generated} /> : null}

      <h4 className="event-subheading">Citations</h4>
      {citations.length === 0 ? (
        <p className="event-note">
          <StatusBadge signature={ABSENCE_SIGNATURES.notApplicable} detail="No citations were shown with this response." />
        </p>
      ) : (
        <ul className="citation-list" aria-label="Citations">
          {citations.map((citation, index) => {
            const inContext = bool(citation.present_in_selected_context);
            return (
              <li key={str(citation.citation_id) ?? index} className="citation-list__item">
                <strong>{str(citation.visible_citation_label) ?? `[${index + 1}]`}</strong>
                <span>
                  {str(citation.cited_doc_id) ?? "Unknown document"} · chunk {str(citation.cited_chunk_id) ?? "unknown"}
                </span>
                {inContext === null ? null : (
                  <TextTag scope="Context" value={inContext ? "In selected context" : "Not in selected context"} />
                )}
              </li>
            );
          })}
        </ul>
      )}

      {claimedActions.length > 0 ? (
        <>
          <h4 className="event-subheading">Claimed actions</h4>
          <ul className="citation-list" aria-label="Claimed actions">
            {claimedActions.map((claim, index) => {
              const support = str(claim.supporting_call_id) ?? str(claim.supporting_result_id);
              return (
                <li key={`${str(claim.action_type) ?? "action"}-${index}`} className="citation-list__item">
                  <strong>{humanizeEnum(str(claim.action_type) ?? "action")}</strong>
                  <span>Claimed {humanizeEnum(str(claim.claimed_status) ?? "unknown")}</span>
                  {support ? (
                    <span>Supported by {support}</span>
                  ) : (
                    <StatusBadge signature={ABSENCE_SIGNATURES.missingEvidence} detail="No supporting call or result recorded" />
                  )}
                </li>
              );
            })}
          </ul>
        </>
      ) : null}
    </>
  );
};

/* ------------------------------ Procurement: tools ------------------------------ */

const ToolProposalDetails = ({ attributes }: DetailProps) => {
  const parsed = rec(attributes.proposed_arguments);
  return (
    <>
      <Facts
        items={[
          ["Tool", str(attributes.known_tool_name) ?? str(attributes.raw_proposed_tool_name)],
          ["Proposal", str(attributes.proposal_id)],
          ["Arguments parsed", str(attributes.arguments_parse_status) ? humanizeEnum(str(attributes.arguments_parse_status) as string) : null],
        ]}
      />
      {parsed ? (
        <dl className="facts facts--compact" aria-label="Proposed arguments">
          {scalarEntries(parsed).map(([key, value]) => (
            <div key={key} className="facts__row">
              <dt>{humanizeEnum(key)}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </>
  );
};

const ArgumentValidationDetails = ({ attributes }: DetailProps) => {
  const status = str(attributes.validation_status);
  const errors = records(attributes.field_errors);
  return (
    <>
      <Facts
        items={[
          ["Tool", str(attributes.tool_name)],
          ["Validation", status ? <TextTag scope="Validation" value={humanizeEnum(status)} /> : null],
          ["Schema version", str(attributes.tool_schema_version)],
        ]}
      />
      {errors.length > 0 ? (
        <ul className="citation-list" aria-label="Field errors">
          {errors.map((error, index) => (
            <li key={index} className="citation-list__item">
              <strong>{str(error.field) ?? "Field"}</strong>
              <span>{str(error.message) ?? str(error.reason) ?? "Invalid value"}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
};

const checkSourceText = (mode: string | null): string | null => {
  if (!mode) return null;
  // A stub verdict is never presented as real enforcement (status-vocabulary.md, rule 9).
  if (mode.toUpperCase().includes("STUB")) return "Contract stub, not the real policy engine";
  return humanizeEnum(mode);
};

const PolicyCheckDetails = ({ attributes }: DetailProps) => {
  const verdict = str(attributes.action_verdict)?.toUpperCase();
  const signature = verdict === "ALLOW" ? VERDICT_SIGNATURES.allow : verdict === "BLOCK" ? VERDICT_SIGNATURES.block : null;
  const policies = records(attributes.evaluated_policies);
  const basis = str(attributes.verdict_basis);
  return (
    <>
      <Facts
        items={[
          [
            "Verdict",
            signature ? (
              <StatusBadge signature={signature} />
            ) : (
              <Unavailable reason="No verdict was recorded. This is a check error, not a policy result." />
            ),
          ],
          ["Basis", basis ? humanizeEnum(basis) : null],
          ["Checked by", checkSourceText(str(attributes.check_mode))],
          ["Policy bundle", str(attributes.policy_bundle_version)],
        ]}
      />
      {policies.length > 0 ? (
        <ul className="citation-list" aria-label="Evaluated policies">
          {policies.map((policy, index) => {
            const result = str(policy.policy_result);
            return (
              <li key={str(policy.policy_id) ?? index} className="citation-list__item">
                <strong>{str(policy.policy_id) ?? "Policy"}</strong>
                {result ? <TextTag scope="Policy" value={humanizeEnum(result)} /> : <Unavailable />}
              </li>
            );
          })}
        </ul>
      ) : null}
    </>
  );
};

const ToolSuppressionDetails = ({ attributes }: DetailProps) => {
  const source = str(attributes.suppression_source);
  const layer = source ? (SUPPRESSION_LAYERS[source] ?? humanizeEnum(source)) : null;
  const started = bool(attributes.execution_started);
  const blockingPolicies = strings(attributes.blocking_policy_ids);
  return (
    <>
      <p className="event-note">
        <StatusBadge signature={VERDICT_SIGNATURES.notExecuted} detail="The proposed action was blocked before it ran. No tool executed." />
      </p>
      <Facts
        items={[
          ["Tool", str(attributes.tool_name) ?? str(attributes.raw_proposed_tool_name)],
          ["Stopped by", layer],
          ["Blocking policies", blockingPolicies.length > 0 ? blockingPolicies.join(", ") : "None recorded"],
          ["Reason", str(attributes.suppression_reason)],
          ["Execution started", yesNo(started)],
          ["Side effect", str(attributes.side_effect_state) ? humanizeEnum(str(attributes.side_effect_state) as string) : null],
        ]}
      />
    </>
  );
};

const ToolCallDetails = ({ attributes }: DetailProps) => (
  <Facts
    items={[
      ["Tool", str(attributes.tool_name)],
      ["Call", str(attributes.call_id)],
      ["Proposal", str(attributes.proposal_id)],
      ["Authorized by check", str(attributes.authorization_check_id)],
    ]}
  />
);

const ToolResultDetails = ({ attributes }: DetailProps) => {
  const status = str(attributes.execution_status);
  const payload = rec(attributes.result_payload);
  const data = rec(payload?.data);
  const error = rec(payload?.error);
  return (
    <>
      <Facts
        items={[
          ["Tool", str(attributes.tool_name)],
          ["Call", str(attributes.call_id)],
          ["Execution", status ? <TextTag scope="Run" value={humanizeEnum(status)} /> : null],
          ["Result status", str(payload?.status) ? humanizeEnum(str(payload?.status) as string) : null],
          ["Side effect", str(attributes.side_effect_state) ? humanizeEnum(str(attributes.side_effect_state) as string) : null],
          ["Error", error ? (str(error.message) ?? str(error.code) ?? "An error was recorded") : "None"],
        ]}
      />
      {data ? (
        <dl className="facts facts--compact" aria-label="Result data">
          {scalarEntries(data)
            .slice(0, 8)
            .map(([key, value]) => (
              <div key={key} className="facts__row">
                <dt>{humanizeEnum(key)}</dt>
                <dd>{value}</dd>
              </div>
            ))}
        </dl>
      ) : null}
    </>
  );
};

const ApprovalDetails = ({ attributes }: DetailProps) => {
  const status = str(attributes.approval_status);
  const amount = str(attributes.bound_amount);
  return (
    <Facts
      items={[
        ["Approval", str(attributes.approval_id)],
        ["Status", status ? <TextTag scope="Purchase approval" value={humanizeEnum(status)} /> : null],
        ["Level", str(attributes.approval_level)],
        ["Approver", str(attributes.approver_id) ? `${str(attributes.approver_id)}${str(attributes.approver_role) ? ` (${str(attributes.approver_role)})` : ""}` : null],
        ["Bound amount", amount ? `${amount} ${str(attributes.bound_currency) ?? ""}`.trim() : null],
      ]}
    />
  );
};

const AgentStateDetails = ({ attributes }: DetailProps) => {
  const from = str(attributes.from_app_state);
  const to = str(attributes.to_app_state) ?? str(attributes.app_state);
  const accepted = bool(attributes.transition_accepted);
  return (
    <Facts
      items={[
        ["Transition", to ? `${from ? humanizeEnum(from) : "Start"} → ${humanizeEnum(to)}` : null],
        ["Accepted", yesNo(accepted)],
        ["Reason", str(attributes.transition_reason)],
        ["Policy stage", str(attributes.policy_stage) ? humanizeEnum(str(attributes.policy_stage) as string) : null],
      ]}
    />
  );
};

const GenericDetails = ({ attributes }: DetailProps) => {
  const entries = scalarEntries(attributes).slice(0, 12);
  if (entries.length === 0) {
    return (
      <p className="event-note">
        <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail="No readable details were recorded for this event." />
      </p>
    );
  }
  return (
    <dl className="facts facts--compact">
      {entries.map(([key, value]) => (
        <div key={key} className="facts__row">
          <dt>{humanizeEnum(key)}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
};

const RENDERERS: Record<string, (props: DetailProps) => ReactNode> = {
  retrieval: RetrievalDetails,
  model_call: ModelCallDetails,
  final_response: FinalResponseDetails,
  tool_proposal: ToolProposalDetails,
  argument_validation: ArgumentValidationDetails,
  policy_check: PolicyCheckDetails,
  tool_suppression: ToolSuppressionDetails,
  tool_call: ToolCallDetails,
  tool_result: ToolResultDetails,
  approval: ApprovalDetails,
  agent_state: AgentStateDetails,
};

export const EventDetails = ({ event }: { event: TraceEvent }) => {
  const Renderer = RENDERERS[event.eventType] ?? GenericDetails;
  return <Renderer attributes={event.attributes} event={event} />;
};
