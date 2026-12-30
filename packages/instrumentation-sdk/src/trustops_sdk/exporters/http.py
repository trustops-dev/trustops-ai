"""HTTP trace, application, and pre-tool policy client built on httpx."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    import httpx


class HttpExportError(RuntimeError):
    """Raised when the TrustOps API returns a non-success transport or HTTP error."""

    def __init__(self, status_code: int, body: Any) -> None:
        super().__init__(f"TrustOps HTTP export failed with status {status_code}: {body}")
        self.status_code = status_code
        self.body = body


class HttpTraceExporter:
    """Submits trace envelopes, manages applications/versions, and queries `/v1/*` over HTTP."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        import httpx as httpx_mod

        if not isinstance(base_url, str):
            raise ValueError("base_url must be a non-empty http(s) URL string.")
        stripped_url = base_url.strip()
        if not stripped_url.startswith(("http://", "https://")) or len(stripped_url) <= len(
            "https://"
        ):
            raise ValueError("base_url must be a valid http:// or https:// URL.")
        if (
            not isinstance(timeout_seconds, (int, float))
            or isinstance(timeout_seconds, bool)
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a finite positive number.")

        self._base_url = stripped_url.rstrip("/")
        self._client = httpx_mod.Client(
            base_url=self._base_url,
            timeout=timeout_seconds,
            transport=transport,
            headers=headers,
        )

    def __enter__(self) -> HttpTraceExporter:
        """Enter context manager returning this exporter instance."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """Close the underlying httpx client on context exit."""
        self.close()

    def close(self) -> None:
        """Close the underlying httpx client."""
        self._client.close()

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        expected_statuses: tuple[int, ...],
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self._client.request(method, path, json=json_body, params=params)
        payload = self._safe_json(response)
        if response.status_code in expected_statuses:
            if isinstance(payload, dict):
                return payload
            if expected_statuses == (200, 201):
                return {"raw": payload}
        raise HttpExportError(response.status_code, payload)

    def export_trace(self, trace_envelope: dict[str, Any]) -> dict[str, Any]:
        """POST a redacted trace envelope to `/v1/traces`."""
        return self._request_json(
            "POST",
            "/v1/traces",
            expected_statuses=(200, 201),
            json_body=trace_envelope,
        )

    def check_pre_tool_policy(self, check_request: dict[str, Any]) -> dict[str, Any]:
        """POST a pre-tool policy check request to `/v1/policy/check`."""
        return self._request_json(
            "POST",
            "/v1/policy/check",
            expected_statuses=(200,),
            json_body=check_request,
        )

    def register_application(self, payload: dict[str, Any]) -> dict[str, Any]:
        """POST `/v1/applications` to register an application."""
        return self._request_json(
            "POST",
            "/v1/applications",
            expected_statuses=(201,),
            json_body=payload,
        )

    def list_applications(self) -> dict[str, Any]:
        """GET `/v1/applications` to list registered applications and versions."""
        return self._request_json("GET", "/v1/applications", expected_statuses=(200,))

    def get_application(self, application_id: str) -> dict[str, Any]:
        """GET `/v1/applications/{application_id}`."""
        encoded_id = quote(application_id, safe="")
        return self._request_json("GET", f"/v1/applications/{encoded_id}", expected_statuses=(200,))

    def register_version(self, application_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """POST `/v1/applications/{application_id}/versions`."""
        encoded_id = quote(application_id, safe="")
        return self._request_json(
            "POST",
            f"/v1/applications/{encoded_id}/versions",
            expected_statuses=(201,),
            json_body=payload,
        )

    def list_versions(
        self,
        application_id: str,
        *,
        artifact_kind: str | None = None,
    ) -> dict[str, Any]:
        """GET `/v1/applications/{application_id}/versions`."""
        encoded_id = quote(application_id, safe="")
        params = {"artifact_kind": artifact_kind} if artifact_kind is not None else None
        return self._request_json(
            "GET",
            f"/v1/applications/{encoded_id}/versions",
            expected_statuses=(200,),
            params=params,
        )

    def list_traces(self, *, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """GET `/v1/traces` with optional filter and pagination parameters."""
        return self._request_json(
            "GET",
            "/v1/traces",
            expected_statuses=(200,),
            params=params,
        )

    def get_trace(self, trace_id: str, *, projection: str = "ui_detail") -> dict[str, Any]:
        """GET `/v1/traces/{trace_id}` under the requested projection."""
        encoded_id = quote(trace_id, safe="")
        return self._request_json(
            "GET",
            f"/v1/traces/{encoded_id}",
            expected_statuses=(200,),
            params={"projection": projection},
        )

    @staticmethod
    def _safe_json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except Exception:
            return response.text
