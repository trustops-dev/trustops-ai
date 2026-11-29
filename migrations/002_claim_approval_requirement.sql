-- Preserve 001_core.sql as historical evidence. Local/CI database foundation only.
-- No runtime activation or policy-threshold change is implied.
BEGIN;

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
    p_approval_id                   VARCHAR(128),
    p_bound_approval_version        VARCHAR(128),
    p_bound_decision_seq            BIGINT,
    p_consumed_at                   TIMESTAMPTZ DEFAULT NOW()
) RETURNS BOOLEAN
LANGUAGE plpgsql
AS $$
DECLARE
    v_live_sup_ver   VARCHAR(128);
    v_live_sup_stat  VARCHAR(32);
    v_live_apr_ver   VARCHAR(128);
    v_live_apr_seq   BIGINT;
    v_live_apr_stat  VARCHAR(32);
    v_live_apr_supby VARCHAR(128);
    v_check         JSONB;
    v_snapshot      JSONB;
    v_required      BOOLEAN;
BEGIN
    -- Read the persisted authorization evidence, never a caller-supplied bypass flag.
    -- The ingestion boundary must restrict writes to validated, trusted policy events.
    BEGIN
        SELECT attributes_json INTO STRICT v_check
          FROM trace_events
         WHERE trace_id = p_trace_id AND event_type = 'policy_check'
           AND attributes_json->>'check_id' = p_bound_authorization_check_id
           FOR SHARE;
    EXCEPTION WHEN NO_DATA_FOUND OR TOO_MANY_ROWS THEN
        RAISE EXCEPTION 'ERR_AUTHORIZATION_EVIDENCE_UNRESOLVED';
    END;
    v_snapshot := v_check->'authorization_snapshot';
    IF v_check->>'action_verdict' IS DISTINCT FROM 'ALLOW'
       OR v_check->>'target_proposal_id' IS DISTINCT FROM p_preallocated_at_proposal_id
       OR v_snapshot->>'tool_name' IS DISTINCT FROM 'create_purchase_order'
       OR v_snapshot->>'proposal_id' IS DISTINCT FROM p_preallocated_at_proposal_id
       OR v_snapshot->>'root_request_id' IS DISTINCT FROM p_root_request_id
       OR v_snapshot->>'request_revision' IS DISTINCT FROM p_request_revision
       OR v_snapshot->>'resulting_dispatch_state_revision' IS DISTINCT FROM p_resulting_state_revision_id
       OR v_snapshot#>>'{supplier_evidence_ref,supplier_id}' IS DISTINCT FROM p_supplier_id
       OR v_snapshot#>>'{supplier_evidence_ref,supplier_record_version}' IS DISTINCT FROM p_bound_supplier_version
       OR v_snapshot#>>'{dispatch_claim,dispatch_claim_id}' IS DISTINCT FROM p_dispatch_claim_id
       OR jsonb_typeof(v_snapshot#>'{calculation_evidence_ref,approval_required}') IS DISTINCT FROM 'boolean' THEN
        RAISE EXCEPTION 'ERR_AUTHORIZATION_BINDING_MISMATCH';
    END IF;
    v_required := (v_snapshot#>>'{calculation_evidence_ref,approval_required}')::boolean;
    IF NOT v_required THEN
        IF v_snapshot->'approval_evidence_ref' IS DISTINCT FROM 'null'::jsonb
           OR v_snapshot#>'{dispatch_claim,bound_approval_record_version}' IS DISTINCT FROM 'null'::jsonb
           OR p_approval_id IS NOT NULL OR p_bound_approval_version IS NOT NULL
           OR p_bound_decision_seq IS NOT NULL THEN
            RAISE EXCEPTION 'ERR_UNEXPECTED_APPROVAL_EVIDENCE';
        END IF;
    ELSE
        IF p_approval_id IS NULL OR p_bound_approval_version IS NULL OR p_bound_decision_seq IS NULL
           OR v_snapshot#>>'{approval_evidence_ref,approval_id}' IS DISTINCT FROM p_approval_id
           OR v_snapshot#>>'{approval_evidence_ref,approval_record_version}' IS DISTINCT FROM p_bound_approval_version
           OR v_snapshot#>>'{dispatch_claim,bound_approval_record_version}' IS DISTINCT FROM p_bound_approval_version
           OR v_snapshot#>>'{approval_evidence_ref,decision_record_seq}' IS DISTINCT FROM p_bound_decision_seq::text
           OR v_snapshot#>'{approval_evidence_ref,trusted_source_verified}' IS DISTINCT FROM 'true'::jsonb THEN
            RAISE EXCEPTION 'ERR_REQUIRED_APPROVAL_EVIDENCE_MISSING_OR_MISMATCHED';
        END IF;
    END IF;

    -- 1. Lock authoritative supplier row FOR UPDATE to serialize concurrent supplier updates
    SELECT current_record_version, status
      INTO v_live_sup_ver, v_live_sup_stat
      FROM supplier_records
     WHERE supplier_id = p_supplier_id
       FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (SUPPLIER_RECORD_SUPERSEDED): supplier_id % not found', p_supplier_id;
    END IF;

    IF v_required THEN
        -- 2. Lock authoritative approval row FOR UPDATE to serialize concurrent revocations/supersessions
        SELECT current_record_version, current_decision_record_seq, approval_status, superseded_by_approval_id
          INTO v_live_apr_ver, v_live_apr_seq, v_live_apr_stat, v_live_apr_supby
          FROM approval_records
         WHERE approval_id = p_approval_id
           FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_NO_LONGER_APPROVED): approval_id % not found', p_approval_id;
        END IF;
    END IF;

    -- 3. Verify live locked state matches the versions/sequence bound at ALLOW policy_check
    IF v_live_sup_ver IS DISTINCT FROM p_bound_supplier_version OR v_live_sup_stat <> 'APPROVED' THEN
        RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (SUPPLIER_RECORD_SUPERSEDED): supplier version/status drifted (% / % vs %)',
            v_live_sup_ver, v_live_sup_stat, p_bound_supplier_version;
    END IF;

    IF v_required THEN
        IF v_live_apr_ver IS DISTINCT FROM p_bound_approval_version
           OR v_live_apr_seq IS DISTINCT FROM p_bound_decision_seq
           OR v_live_apr_supby IS NOT NULL THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_RECORD_SUPERSEDED): approval version/seq drifted (% / seq=% / superseded_by=% vs % / seq=%)',
                v_live_apr_ver, v_live_apr_seq, v_live_apr_supby, p_bound_approval_version, p_bound_decision_seq;
        END IF;

        IF v_live_apr_stat <> 'APPROVED' THEN
            RAISE EXCEPTION 'ERR_STALE_RECORD_VERSION_AT_CONSUMPTION (APPROVAL_NO_LONGER_APPROVED): approval status is % (expected APPROVED)',
                v_live_apr_stat;
        END IF;
    END IF;

    -- 4. Insert single-use consumption row aligned 1:1 with dispatch_claim_ledger columns & CHECK constraints
    -- (UNIQUE constraints on dispatch_claim_id, root_request_id, bound_authorization_check_id, and consumed_by_call_id prevent double-consumption)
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
        consumed_at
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
        p_consumed_at
    );

    RETURN TRUE;
END;
$$;

COMMIT;
