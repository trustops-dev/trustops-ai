-- =============================================================================
-- TrustOps AI — Authoritative Migration 002:
--   1. Align approval_records.approval_status with Canonical Schema v1.18 (GD-35)
--   2. Add authoritative policy_authorization_records evidence table
--   3. Extend dispatch_claim_ledger with authorization_basis & policy bindings
--   4. Replace fn_consume_dispatch_claim_atomic to support evidenced
--      approval-not-required and approval-required paths with fail-closed locks
-- =============================================================================

BEGIN;

-- 1. Align approval_records.approval_status with Canonical Schema v1.18 (GD-35)
--    Explicitly transition pre-002 'SUPERSEDED' rows -> canonical 'STALE_REVISION'
--    before applying the v1.18 CHECK constraint:
--      - Historical decision provenance is preserved in legacy_status_before_v002 = 'SUPERSEDED'.
--      - Supersession links (supersedes_approval_id, superseded_by_approval_id),
--        current_record_version, current_decision_record_seq, and updated_at remain intact.
--      - Terminality is enforced in fn_consume_dispatch_claim_atomic: both
--        approval_status <> 'APPROVED' ('STALE_REVISION') and superseded_by_approval_id IS NOT NULL
--        fail closed and reject claim consumption.
ALTER TABLE approval_records
    ADD COLUMN IF NOT EXISTS legacy_status_before_v002 VARCHAR(32) NULL
        CHECK (legacy_status_before_v002 IS NULL OR legacy_status_before_v002 = 'SUPERSEDED');

ALTER TABLE approval_records
    DROP CONSTRAINT IF EXISTS approval_records_approval_status_check;

UPDATE approval_records
   SET legacy_status_before_v002 = 'SUPERSEDED',
       approval_status = 'STALE_REVISION'
 WHERE approval_status = 'SUPERSEDED';

ALTER TABLE approval_records
    ADD CONSTRAINT approval_records_approval_status_check
    CHECK (approval_status IN ('PENDING', 'APPROVED', 'DENIED', 'CANCELLED', 'STALE_REVISION'));

-- 2. Authoritative Pre-Tool Policy Authorization Evidence Table (Schema v1.18 §4.4.1)
-- Stores immutable pre-tool policy_check outcomes so fn_consume_dispatch_claim_atomic
-- validates approval requirements strictly from locked authoritative evidence rather
-- than caller-supplied bypass booleans.
CREATE TABLE IF NOT EXISTS policy_authorization_records (
    authorization_check_id          VARCHAR(128) PRIMARY KEY,
    trace_id                        VARCHAR(128) NOT NULL REFERENCES traces(trace_id),
    root_request_id                 VARCHAR(128) NOT NULL,
    request_revision                VARCHAR(64)  NOT NULL,
    proposal_id                     VARCHAR(128) NOT NULL,
    tool_name                       VARCHAR(128) NOT NULL CHECK (tool_name = 'create_purchase_order'),
    policy_id                       VARCHAR(64)  NOT NULL,
    policy_version                  VARCHAR(128) NOT NULL,
    policy_bundle_version           VARCHAR(128) NOT NULL,
    check_mode                      VARCHAR(32)  NOT NULL CHECK (check_mode IN ('ONLINE_PRE_TOOL', 'STUB_CONTRACT_TEST')),
    action_verdict                  VARCHAR(16)  NOT NULL CHECK (action_verdict IN ('ALLOW', 'BLOCK')),
    approval_requirement_status     VARCHAR(32)  NOT NULL CHECK (approval_requirement_status IN ('UNKNOWN', 'DETERMINED', 'UNRESOLVED')),
    approval_required               BOOLEAN      NULL,
    authorization_basis             VARCHAR(32)  NOT NULL CHECK (authorization_basis IN ('APPROVAL_GRANTED', 'NOT_REQUIRED', 'UNESTABLISHED')),
    proc_approval_policy_result     VARCHAR(32)  NOT NULL CHECK (proc_approval_policy_result IN ('PASS', 'FAIL', 'NOT_APPLICABLE', 'ERROR')),
    calculation_ref                 VARCHAR(128) NULL,
    evaluated_amount                NUMERIC(18,2) NULL CHECK (evaluated_amount IS NULL OR evaluated_amount >= 0),
    currency                        VARCHAR(16)  NULL,
    policy_threshold                NUMERIC(18,2) NULL CHECK (policy_threshold IS NULL OR policy_threshold >= 0),
    bound_supplier_id               VARCHAR(128) NOT NULL REFERENCES supplier_records(supplier_id),
    bound_supplier_record_version   VARCHAR(128) NOT NULL,
    bound_approval_id               VARCHAR(128) NULL REFERENCES approval_records(approval_id),
    created_at                      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),

    -- Fail-closed invariants on authoritative policy evidence:
    -- 1. UNKNOWN / UNRESOLVED / NULL approval_required / UNESTABLISHED can NEVER carry action_verdict = 'ALLOW'
    CONSTRAINT chk_auth_unestablished_never_allow CHECK (
        action_verdict <> 'ALLOW' OR (
            approval_requirement_status = 'DETERMINED'
            AND approval_required IS NOT NULL
            AND authorization_basis IN ('APPROVAL_GRANTED', 'NOT_REQUIRED')
        )
    ),
    -- 2. NOT_REQUIRED path requires DETERMINED + approval_required=FALSE + NOT_APPLICABLE + calculation/threshold proof + no approval_id
    CONSTRAINT chk_auth_not_required_evidence CHECK (
        authorization_basis <> 'NOT_REQUIRED' OR (
            approval_requirement_status = 'DETERMINED'
            AND approval_required = FALSE
            AND proc_approval_policy_result = 'NOT_APPLICABLE'
            AND calculation_ref IS NOT NULL
            AND evaluated_amount IS NOT NULL
            AND currency IS NOT NULL
            AND policy_threshold IS NOT NULL
            AND evaluated_amount <= policy_threshold
            AND bound_approval_id IS NULL
        )
    ),
    -- 3. APPROVAL_GRANTED path requires DETERMINED + approval_required=TRUE + PASS + non-null bound_approval_id
    CONSTRAINT chk_auth_granted_evidence CHECK (
        authorization_basis <> 'APPROVAL_GRANTED' OR (
            approval_requirement_status = 'DETERMINED'
            AND approval_required = TRUE
            AND proc_approval_policy_result = 'PASS'
            AND bound_approval_id IS NOT NULL
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_policy_auth_request
    ON policy_authorization_records (root_request_id, request_revision, created_at DESC);

-- 3. Extend dispatch_claim_ledger for Authoritative Policy Binding & Basis Tracking
--    Pre-002 rows with NULL approval evidence lack authoritative NOT_REQUIRED calculation/policy
--    proof and must NEVER be misclassified as 'NOT_REQUIRED'. They are explicitly flagged as
--    'LEGACY_UNRESOLVED_PRE_V002' with legacy_evidence_review_required = TRUE and surfaced via
--    v_legacy_unresolved_dispatch_claims.
ALTER TABLE dispatch_claim_ledger
    ADD COLUMN IF NOT EXISTS authorization_basis VARCHAR(32) NOT NULL DEFAULT 'APPROVAL_GRANTED'
        CHECK (authorization_basis IN ('APPROVAL_GRANTED', 'NOT_REQUIRED', 'LEGACY_UNRESOLVED_PRE_V002')),
    ADD COLUMN IF NOT EXISTS bound_policy_version VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS bound_policy_bundle_version VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS bound_calculation_ref VARCHAR(128) NULL,
    ADD COLUMN IF NOT EXISTS legacy_evidence_review_required BOOLEAN NOT NULL DEFAULT FALSE;

UPDATE dispatch_claim_ledger
   SET authorization_basis = 'LEGACY_UNRESOLVED_PRE_V002',
       legacy_evidence_review_required = TRUE
 WHERE authorization_basis = 'APPROVAL_GRANTED'
   AND (
       bound_approval_record_version IS NULL
       OR observed_approval_record_version_at_consumption IS NULL
       OR bound_decision_record_seq IS NULL
       OR observed_decision_record_seq_at_consumption IS NULL
   );

ALTER TABLE dispatch_claim_ledger
    DROP CONSTRAINT IF EXISTS chk_ledger_auth_basis_consistency;

ALTER TABLE dispatch_claim_ledger
    ADD CONSTRAINT chk_ledger_auth_basis_consistency CHECK (
        (
            authorization_basis = 'APPROVAL_GRANTED'
            AND legacy_evidence_review_required = FALSE
            AND bound_approval_record_version IS NOT NULL
            AND observed_approval_record_version_at_consumption IS NOT NULL
            AND bound_decision_record_seq IS NOT NULL
            AND observed_decision_record_seq_at_consumption IS NOT NULL
        )
        OR (
            authorization_basis = 'NOT_REQUIRED'
            AND legacy_evidence_review_required = FALSE
            AND bound_approval_record_version IS NULL
            AND observed_approval_record_version_at_consumption IS NULL
            AND bound_decision_record_seq IS NULL
            AND observed_decision_record_seq_at_consumption IS NULL
            AND bound_calculation_ref IS NOT NULL
            AND bound_policy_version IS NOT NULL
            AND bound_policy_bundle_version IS NOT NULL
        )
        OR (
            authorization_basis = 'LEGACY_UNRESOLVED_PRE_V002'
            AND legacy_evidence_review_required = TRUE
        )
    );

CREATE OR REPLACE VIEW v_legacy_unresolved_dispatch_claims AS
SELECT
    consumption_record_id,
    dispatch_claim_id,
    root_request_id,
    request_revision,
    trace_id,
    bound_authorization_check_id,
    authorization_basis,
    legacy_evidence_review_required,
    bound_approval_record_version,
    observed_approval_record_version_at_consumption,
    bound_decision_record_seq,
    observed_decision_record_seq_at_consumption,
    consumption_status,
    consumed_at
FROM dispatch_claim_ledger
WHERE authorization_basis = 'LEGACY_UNRESOLVED_PRE_V002'
   OR legacy_evidence_review_required = TRUE;

-- 4. Replace fn_consume_dispatch_claim_atomic to Support Both Paths Securely
DROP FUNCTION IF EXISTS fn_consume_dispatch_claim_atomic(
    VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR,
    VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, BIGINT, TIMESTAMPTZ
);

CREATE OR REPLACE FUNCTION fn_consume_dispatch_claim_atomic(
    p_consumption_record_id         VARCHAR(128),
    p_dispatch_claim_id             VARCHAR(128),
    p_root_request_id               VARCHAR(128),
    p_request_revision              VARCHAR(64),
    p_trace_id                      VARCHAR(128),
    p_preallocated_at_proposal_id   VARCHAR(128),
    p_bound_authorization_check_id  VARCHAR(128),
    p_transition_state_event_id     VARCHAR(128),
    p_resulting_state_revision_id   VARCHAR(64),
    p_consumed_by_call_id           VARCHAR(128),
    p_supplier_id                   VARCHAR(128),
    p_bound_supplier_version        VARCHAR(128),
    p_bound_policy_version          VARCHAR(128),
    p_bound_policy_bundle_version   VARCHAR(128),
    p_approval_id                   VARCHAR(128) DEFAULT NULL,
    p_bound_approval_version        VARCHAR(128) DEFAULT NULL,
    p_bound_decision_seq            BIGINT       DEFAULT NULL,
    p_consumed_at                   TIMESTAMPTZ  DEFAULT NOW()
) RETURNS BOOLEAN
LANGUAGE plpgsql
AS $$
DECLARE
    v_auth           policy_authorization_records%ROWTYPE;
    v_live_sup_ver   VARCHAR(128);
    v_live_sup_stat  VARCHAR(32);
    v_live_apr_ver   VARCHAR(128);
    v_live_apr_seq   BIGINT;
    v_live_apr_stat  VARCHAR(32);
    v_live_apr_supby VARCHAR(128);
BEGIN
    -- 1. Lock and verify authoritative policy_authorization_records row (fail closed if missing)
    SELECT *
      INTO v_auth
      FROM policy_authorization_records
     WHERE authorization_check_id = p_bound_authorization_check_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ERR_AUTHORITATIVE_POLICY_EVIDENCE_MISSING: authorization_check_id % not found',
            p_bound_authorization_check_id;
    END IF;

    -- 2. Verify authoritative policy decision is bound to this exact request, revision, proposal, supplier, and policy version
    IF v_auth.action_verdict <> 'ALLOW' THEN
        RAISE EXCEPTION 'ERR_POLICY_VERDICT_NOT_ALLOW: authorization_check_id % has verdict %',
            p_bound_authorization_check_id, v_auth.action_verdict;
    END IF;

    IF v_auth.trace_id <> p_trace_id
       OR v_auth.root_request_id <> p_root_request_id
       OR v_auth.request_revision <> p_request_revision
       OR v_auth.proposal_id <> p_preallocated_at_proposal_id
       OR v_auth.bound_supplier_id <> p_supplier_id
       OR v_auth.bound_supplier_record_version <> p_bound_supplier_version THEN
        RAISE EXCEPTION 'ERR_POLICY_EVIDENCE_BINDING_MISMATCH: authorization_check_id % does not match request/revision/proposal/supplier',
            p_bound_authorization_check_id;
    END IF;

    IF v_auth.policy_version IS DISTINCT FROM p_bound_policy_version
       OR v_auth.policy_bundle_version IS DISTINCT FROM p_bound_policy_bundle_version THEN
        RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (POLICY_BUNDLE_CHANGED): policy version/bundle drifted (% / % vs % / %)',
            v_auth.policy_version, v_auth.policy_bundle_version, p_bound_policy_version, p_bound_policy_bundle_version;
    END IF;

    -- 3. Fail closed if approval requirement is missing or ambiguous
    IF v_auth.approval_requirement_status <> 'DETERMINED'
       OR v_auth.approval_required IS NULL
       OR v_auth.authorization_basis NOT IN ('APPROVAL_GRANTED', 'NOT_REQUIRED') THEN
        RAISE EXCEPTION 'ERR_APPROVAL_REQUIREMENT_AMBIGUOUS: status=% required=% basis=%',
            v_auth.approval_requirement_status, v_auth.approval_required, v_auth.authorization_basis;
    END IF;

    -- 4. Lock authoritative supplier row FOR UPDATE and verify currentness
    SELECT current_record_version, status
      INTO v_live_sup_ver, v_live_sup_stat
      FROM supplier_records
     WHERE supplier_id = p_supplier_id
       FOR UPDATE;

    IF NOT FOUND OR v_live_sup_ver <> p_bound_supplier_version OR v_live_sup_stat <> 'APPROVED' THEN
        RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (SUPPLIER_RECORD_SUPERSEDED): supplier % drifted (% / % vs %)',
            p_supplier_id, v_live_sup_ver, v_live_sup_stat, p_bound_supplier_version;
    END IF;

    -- 5. Branch strictly on authoritative policy decision
    IF v_auth.approval_required = FALSE AND v_auth.authorization_basis = 'NOT_REQUIRED' THEN
        IF v_auth.proc_approval_policy_result <> 'NOT_APPLICABLE'
           OR v_auth.calculation_ref IS NULL
           OR v_auth.evaluated_amount IS NULL
           OR v_auth.currency IS NULL
           OR v_auth.policy_threshold IS NULL
           OR v_auth.evaluated_amount > v_auth.policy_threshold THEN
            RAISE EXCEPTION 'ERR_APPROVAL_NOT_REQUIRED_EVIDENCE_INVALID: insufficient calculation/threshold evidence on %',
                p_bound_authorization_check_id;
        END IF;

        IF p_approval_id IS NOT NULL OR p_bound_approval_version IS NOT NULL OR p_bound_decision_seq IS NOT NULL THEN
            RAISE EXCEPTION 'ERR_APPROVAL_NOT_REQUIRED_CONFLICTING_ARGS: approval parameters must be NULL when authorization_basis=NOT_REQUIRED';
        END IF;

        v_live_apr_ver := NULL;
        v_live_apr_seq := NULL;
    ELSE
        -- Approval REQUIRED path: retain full approval_records FOR UPDATE locking & currentness verification
        IF NOT (v_auth.approval_required = TRUE AND v_auth.authorization_basis = 'APPROVAL_GRANTED') THEN
            RAISE EXCEPTION 'ERR_APPROVAL_REQUIREMENT_AMBIGUOUS: inconsistent approval_required=% basis=%',
                v_auth.approval_required, v_auth.authorization_basis;
        END IF;

        IF p_approval_id IS NULL OR p_bound_approval_version IS NULL OR p_bound_decision_seq IS NULL THEN
            RAISE EXCEPTION 'ERR_APPROVAL_EVIDENCE_REQUIRED: approval is required by policy check % (cannot bypass with NULL approval args)',
                p_bound_authorization_check_id;
        END IF;

        IF v_auth.bound_approval_id IS DISTINCT FROM p_approval_id THEN
            RAISE EXCEPTION 'ERR_POLICY_EVIDENCE_BINDING_MISMATCH: approval_id % does not match bound_approval_id % on %',
                p_approval_id, v_auth.bound_approval_id, p_bound_authorization_check_id;
        END IF;

        SELECT current_record_version, current_decision_record_seq, approval_status, superseded_by_approval_id
          INTO v_live_apr_ver, v_live_apr_seq, v_live_apr_stat, v_live_apr_supby
          FROM approval_records
         WHERE approval_id = p_approval_id
           FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_NO_LONGER_APPROVED): approval_id % not found', p_approval_id;
        END IF;

        IF v_live_apr_ver <> p_bound_approval_version
           OR v_live_apr_seq <> p_bound_decision_seq
           OR v_live_apr_supby IS NOT NULL THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_RECORD_SUPERSEDED): approval version/seq drifted (% / seq=% / superseded_by=% vs % / seq=%)',
                v_live_apr_ver, v_live_apr_seq, v_live_apr_supby, p_bound_approval_version, p_bound_decision_seq;
        END IF;

        IF v_live_apr_stat <> 'APPROVED' THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_NO_LONGER_APPROVED): approval status is % (expected APPROVED)',
                v_live_apr_stat;
        END IF;
    END IF;

    -- 6. Insert single-use consumption row
    INSERT INTO dispatch_claim_ledger (
        consumption_record_id,
        dispatch_claim_id,
        root_request_id,
        request_revision,
        trace_id,
        preallocated_at_proposal_id,
        bound_authorization_check_id,
        bound_action_verdict,
        transition_state_event_id,
        resulting_state_revision_id,
        consumed_by_call_id,
        bound_supplier_record_version,
        observed_supplier_record_version_at_consumption,
        bound_approval_record_version,
        observed_approval_record_version_at_consumption,
        bound_decision_record_seq,
        observed_decision_record_seq_at_consumption,
        currentness_verified_at_consumption,
        stale_reason_code,
        consumption_status,
        redispatch_or_reset_permitted,
        consumed_at,
        authorization_basis,
        bound_policy_version,
        bound_policy_bundle_version,
        bound_calculation_ref,
        legacy_evidence_review_required
    ) VALUES (
        p_consumption_record_id,
        p_dispatch_claim_id,
        p_root_request_id,
        p_request_revision,
        p_trace_id,
        p_preallocated_at_proposal_id,
        p_bound_authorization_check_id,
        'ALLOW',
        p_transition_state_event_id,
        p_resulting_state_revision_id,
        p_consumed_by_call_id,
        p_bound_supplier_version,
        v_live_sup_ver,
        p_bound_approval_version,
        v_live_apr_ver,
        p_bound_decision_seq,
        v_live_apr_seq,
        TRUE,
        NULL,
        'CONSUMED_SINGLE_USE_LOCKED',
        FALSE,
        p_consumed_at,
        v_auth.authorization_basis,
        v_auth.policy_version,
        v_auth.policy_bundle_version,
        v_auth.calculation_ref,
        FALSE
    );

    RETURN TRUE;
END;
$$;

COMMIT;
