"""HTTP trace and pre-tool policy exporter built on httpx."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx


class HttpExportError(RuntimeError):
    """Raised when the TrustOps API returns a non-success transport or HTTP error."""

    def __init__(self, status_code: int, body: Any) -> None:
        super().__init__(f"TrustOps HTTP export failed with status {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class HttpTraceExporter:
    """Submits trace envelopes and pre-tool policy check requests over HTTP."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        import httpx as httpx_mod

        self._base_url = base_url.rstrip("/")
        self._client = httpx_mod.Client(
            base_url=self._base_url,
            timeout=timeout_seconds,
            transport=transport,
            headers=headers,
        )

    def close(self) -> None:
        """Close the underlying httpx client."""
        self._client.close()

    def export_trace(self, trace_envelope: dict[str, Any]) -> dict[str, Any]:
        """POST a redacted trace envelope to `/api/v1/traces`."""
        response = self._client.post("/api/v1/traces", json=trace_envelope)
        payload = self._safe_json(response)
        if response.status_code in (200, 201):
            return dict(payload) if isinstance(payload, dict) else {"raw": payload}
        raise HttpExportError(response.status_code, payload)

    def check_pre_tool_policy(self, check_request: dict[str, Any]) -> dict[str, Any]:
        """POST a pre-tool policy check request to `/api/v1/policy/check`."""
        response = self._client.post("/api/v1/policy/check", json=check_request)
        payload = self._safe_json(response)
        if response.status_code == 200 and isinstance(payload, dict):
            return payload
        raise HttpExportError(response.status_code, payload)

    @staticmethod
    def _safe_json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except Exception:
            return response.text
