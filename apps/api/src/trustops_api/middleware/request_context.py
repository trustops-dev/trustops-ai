"""Request timing context middleware."""

from __future__ import annotations

import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Measure monotonic request execution latency and emit X-Process-Time-Ms."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start_ns = time.monotonic_ns()
        response = await call_next(request)
        elapsed_ms = max(0, (time.monotonic_ns() - start_ns) // 1_000_000)
        response.headers["X-Process-Time-Ms"] = str(elapsed_ms)
        return response
