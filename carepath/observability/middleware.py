from __future__ import annotations

import re
import uuid

from django.db import DatabaseError

from carepath.observability.tracing import correlation_context, span

WORKFLOW_PATH = re.compile(r"^/api/v1/workflows/(?P<workflow_id>[0-9a-fA-F-]{36})(?:/|$)")


def _correlation_for_request(request) -> uuid.UUID:
    supplied = request.headers.get("X-Correlation-ID", "").strip()
    try:
        return uuid.UUID(supplied) if supplied else _workflow_correlation(request.path)
    except ValueError:
        return _workflow_correlation(request.path)


def _workflow_correlation(path: str) -> uuid.UUID:
    match = WORKFLOW_PATH.match(path)
    if match:
        try:
            from carepath.models import WorkflowRun

            value = (
                WorkflowRun.objects.filter(pk=match.group("workflow_id"))
                .values_list("correlation_id", flat=True)
                .first()
            )
            if value:
                return value
        except DatabaseError:
            # Tracing must not make a request unavailable during database recovery.
            return uuid.uuid4()
    return uuid.uuid4()


class CorrelationTracingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        correlation_id = _correlation_for_request(request)
        request.correlation_id = correlation_id
        with correlation_context(correlation_id):
            with span(
                "HTTP request",
                metadata={"method": request.method, "path": request.path},
            ) as http_span:
                response = self.get_response(request)
                http_span.set(status_code=response.status_code)
        response["X-Correlation-ID"] = str(correlation_id)
        return response
