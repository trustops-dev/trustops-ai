"""High-level TrustOps Python SDK client."""

from __future__ import annotations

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
        try:
            yield ctx
        finally:
            if auto_submit:
                self.submit_trace(ctx, execution_status=execution_status)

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
    ) -> dict[str, Any]:
        """Call `/api/v1/policy/check` with explicit environment context."""
        payload = {
            "check_id": check_id,
            "environment": self.config.environment,
            "authorization_snapshot": authorization_snapshot,
            "simulate_verdict": simulate_verdict,
        }
        return self._exporter.check_pre_tool_policy(payload)
