"""High-level TrustOps Python SDK client."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from .config import SdkConfig
from .context import TraceContext
from .exporters.http import HttpTraceExporter
from .exporters.jsonl import JsonlTraceExporter
from .redaction import redact_sensitive_fields

if TYPE_CHECKING:
    import httpx

logger = logging.getLogger(__name__)


class PolicyBindingMismatchError(ValueError):
    """Raised when a policy check response does not match requested bundle/KB bindings."""


def _format_safe_export_diagnostic(export_exc: BaseException) -> str:
    """Build a safe diagnostic summary without interpolating raw messages or response bodies."""
    exc_type = type(export_exc).__name__
    status_code = getattr(export_exc, "status_code", None)
    if isinstance(status_code, int) and not isinstance(status_code, bool):
        return (
            f"TrustOps auto_submit export failed: "
            f"exception_type={exc_type}, http_status={status_code}"
        )
    return f"TrustOps auto_submit export failed: exception_type={exc_type}, http_status=unavailable"


class TrustOpsClient:
    """Coordinates TraceContext lifecycle, secret redaction, and trace/policy export."""

    def __init__(
        self,
        config: SdkConfig,
        *,
        exporter: HttpTraceExporter | None = None,
        transport: httpx.BaseTransport | None = None,
        jsonl_exporter: JsonlTraceExporter | None = None,
    ) -> None:
        self.config = config
        self._owns_exporter = exporter is None
        self._exporter = exporter or HttpTraceExporter(
            config.api_base_url,
            timeout_seconds=config.timeout_seconds,
            transport=transport,
        )
        self._jsonl_exporter = jsonl_exporter
        self.last_auto_submit_error: BaseException | None = None

    def __enter__(self) -> TrustOpsClient:
        """Enter context manager returning this client instance."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close the managed HTTP exporter on context exit."""
        self.close()

    def close(self) -> None:
        """Close the managed HTTP exporter if owned by this client."""
        if self._owns_exporter:
            self._exporter.close()

    @contextmanager
    def start_trace(
        self,
        *,
        request: dict[str, Any],
        versions: dict[str, Any] | None = None,
        metadata_availability: dict[str, Any] | None = None,
        execution_budget_telemetry: dict[str, Any] | None = None,
        scenario_metadata: dict[str, Any] | None = None,
        is_partial_walkthrough: bool = False,
        trace_id: str | None = None,
        auto_submit: bool = False,
        execution_status: str = "COMPLETED",
        exception_execution_status: str = "RUNTIME_ERROR",
    ) -> Iterator[TraceContext]:
        """Create a TraceContext configured with client defaults."""
        merged_versions = {**self.config.versions, **(versions or {})}
        ctx = TraceContext(
            application_id=self.config.application_id,
            application_type=self.config.application_type,
            environment=self.config.environment,
            ingestion_mode=self.config.ingestion_mode,
            schema_version=self.config.schema_version,
            versions=merged_versions,
            request=request,
            metadata_availability=metadata_availability,
            execution_budget_telemetry=execution_budget_telemetry,
            scenario_metadata=scenario_metadata,
            is_partial_walkthrough=is_partial_walkthrough,
            trace_id=trace_id,
        )
        app_exc: BaseException | None = None
        self.last_auto_submit_error = None
        try:
            yield ctx
        except BaseException as exc:
            app_exc = exc
            raise
        finally:
            if auto_submit:
                target_status = (
                    None
                    if ctx.is_finalized
                    else (exception_execution_status if app_exc is not None else execution_status)
                )
                if app_exc is not None:
                    try:
                        self.submit_trace(ctx, execution_status=target_status)
                    except Exception as export_exc:
                        ctx.last_export_error = export_exc
                        self.last_auto_submit_error = export_exc
                        diagnostic = _format_safe_export_diagnostic(export_exc)
                        logger.warning("%s", diagnostic)
                        if hasattr(app_exc, "add_note"):
                            app_exc.add_note(diagnostic)
                else:
                    self.submit_trace(ctx, execution_status=target_status)

    def redact_envelope(self, trace_envelope: dict[str, Any]) -> dict[str, Any]:
        """Apply configured sensitive-field redaction to a trace envelope."""
        redacted = redact_sensitive_fields(
            trace_envelope,
            sensitive_keys=self.config.sensitive_keys,
        )
        return dict(redacted) if isinstance(redacted, dict) else {}

    def submit_trace(
        self,
        trace_or_ctx: TraceContext | dict[str, Any],
        *,
        execution_status: str | None = None,
    ) -> dict[str, Any]:
        """Redact and export a trace envelope via HTTP (and optional JSONL)."""
        raw_envelope = (
            trace_or_ctx.to_envelope(execution_status=execution_status)
            if isinstance(trace_or_ctx, TraceContext)
            else trace_or_ctx
        )
        redacted = self.redact_envelope(raw_envelope)
        if self._jsonl_exporter is not None:
            self._jsonl_exporter.export_trace(redacted)
        return self._exporter.export_trace(redacted)

    def check_pre_tool_policy(
        self,
        *,
        check_id: str,
        authorization_snapshot: dict[str, Any],
        simulate_verdict: str = "ALLOW",
        policy_bundle_version: str | None = None,
        policy_kb_version: str | None = None,
    ) -> dict[str, Any]:
        """Call `/v1/policy/check` with explicit environment and policy binding verification."""
        if self.config.environment in {"prod", "staging"}:
            raise PolicyBindingMismatchError(
                f"ERR_POLICY_CHECK_MODE_INVALID: STUB_CONTRACT_TEST pre-tool policy check "
                f"is forbidden in environment={self.config.environment!r}."
            )
        if not isinstance(authorization_snapshot, dict):
            raise PolicyBindingMismatchError("authorization_snapshot must be a dict.")
        expected_proposal_id = authorization_snapshot.get("proposal_id")
        if not isinstance(expected_proposal_id, str) or not expected_proposal_id.strip():
            raise PolicyBindingMismatchError(
                "authorization_snapshot.proposal_id must be a non-empty string."
            )
        if simulate_verdict not in {"ALLOW", "BLOCK"}:
            raise ValueError(
                f"simulate_verdict must be 'ALLOW' or 'BLOCK', got {simulate_verdict!r}."
            )
        resolved_bundle = policy_bundle_version or self.config.versions.get("policy_bundle_version")
        resolved_kb = policy_kb_version or self.config.versions.get("policy_kb_version")
        payload: dict[str, Any] = {
            "check_id": check_id,
            "environment": self.config.environment,
            "check_mode": "STUB_CONTRACT_TEST",
            "authorization_snapshot": authorization_snapshot,
            "simulate_verdict": simulate_verdict,
        }
        if resolved_bundle is not None:
            payload["policy_bundle_version"] = resolved_bundle
        if resolved_kb is not None:
            payload["policy_kb_version"] = resolved_kb

        result = self._exporter.check_pre_tool_policy(payload)
        if result.get("check_mode") != "STUB_CONTRACT_TEST":
            raise PolicyBindingMismatchError(
                f"Expected check_mode='STUB_CONTRACT_TEST', got {result.get('check_mode')!r}."
            )
        if result.get("check_id") != check_id:
            raise PolicyBindingMismatchError(
                f"Requested check_id={check_id!r}, got {result.get('check_id')!r}."
            )
        if result.get("action_verdict") not in {"ALLOW", "BLOCK"}:
            raise PolicyBindingMismatchError(
                f"Expected action_verdict in {{'ALLOW', 'BLOCK'}}, got {result.get('action_verdict')!r}."
            )
        target_proposal_id = result.get("target_proposal_id")
        if (
            not isinstance(target_proposal_id, str)
            or not target_proposal_id.strip()
            or target_proposal_id != expected_proposal_id
        ):
            raise PolicyBindingMismatchError(
                f"Requested target_proposal_id={expected_proposal_id!r}, "
                f"got {target_proposal_id!r}."
            )
        if resolved_bundle is not None and result.get("policy_bundle_version") != resolved_bundle:
            raise PolicyBindingMismatchError(
                f"Requested policy_bundle_version={resolved_bundle!r}, "
                f"got {result.get('policy_bundle_version')!r}."
            )
        if resolved_kb is not None and result.get("policy_kb_version") != resolved_kb:
            raise PolicyBindingMismatchError(
                f"Requested policy_kb_version={resolved_kb!r}, "
                f"got {result.get('policy_kb_version')!r}."
            )
        return result

    def register_application(
        self,
        *,
        display_name: str,
        owner_team: str,
        application_id: str | None = None,
        application_type: str | None = None,
    ) -> dict[str, Any]:
        """Register an application via `POST /v1/applications`."""
        payload = {
            "application_id": application_id or self.config.application_id,
            "application_type": application_type or self.config.application_type,
            "display_name": display_name,
            "owner_team": owner_team,
        }
        return self._exporter.register_application(payload)

    def list_applications(self) -> dict[str, Any]:
        """List registered applications via `GET /v1/applications`."""
        return self._exporter.list_applications()

    def get_application(self, application_id: str | None = None) -> dict[str, Any]:
        """Fetch an application via `GET /v1/applications/{application_id}`."""
        return self._exporter.get_application(application_id or self.config.application_id)

    def register_version(
        self,
        *,
        version_entry_id: str,
        artifact_kind: str,
        version_tag: str,
        application_id: str | None = None,
        pairing_or_membership_ref: str | None = None,
        config_payload: dict[str, Any] | None = None,
        extra_fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Register an immutable version artifact via `POST /v1/applications/{id}/versions`."""
        payload: dict[str, Any] = {
            "version_entry_id": version_entry_id,
            "artifact_kind": artifact_kind,
            "version_tag": version_tag,
        }
        if pairing_or_membership_ref is not None:
            payload["pairing_or_membership_ref"] = pairing_or_membership_ref
        if config_payload is not None:
            payload["config_payload"] = config_payload
        if extra_fields:
            payload.update(extra_fields)
        return self._exporter.register_version(
            application_id or self.config.application_id, payload
        )

    def list_versions(
        self,
        *,
        application_id: str | None = None,
        artifact_kind: str | None = None,
    ) -> dict[str, Any]:
        """List registered versions via `GET /v1/applications/{id}/versions`."""
        return self._exporter.list_versions(
            application_id or self.config.application_id,
            artifact_kind=artifact_kind,
        )

    def list_traces(
        self,
        *,
        application_id: str | None = None,
        application_type: str | None = None,
        application_version: str | None = None,
        execution_status: str | None = None,
        failure_class: str | None = None,
        started_from: str | None = None,
        started_to: str | None = None,
        page: int = 1,
        page_size: int = 25,
        projection: str = "ui_detail",
    ) -> dict[str, Any]:
        """Query filtered, paginated traces via `GET /v1/traces`."""
        raw_params: dict[str, Any] = {
            "application_id": application_id,
            "application_type": application_type,
            "application_version": application_version,
            "execution_status": execution_status,
            "failure_class": failure_class,
            "started_from": started_from,
            "started_to": started_to,
            "page": page,
            "page_size": page_size,
            "projection": projection,
        }
        params = {k: v for k, v in raw_params.items() if v is not None}
        return self._exporter.list_traces(params=params)

    def get_trace(self, trace_id: str, *, projection: str = "ui_detail") -> dict[str, Any]:
        """Fetch a full trace and ordered events via `GET /v1/traces/{trace_id}`."""
        return self._exporter.get_trace(trace_id, projection=projection)
