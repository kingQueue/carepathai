from __future__ import annotations

import hashlib
import time

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse


class RequestSizeLimitMiddleware:
    """Reject oversized bodies before parsers or model-facing code can allocate them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            content_length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            return JsonResponse({"error": {"code": "invalid_content_length"}}, status=400)
        if content_length > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
            return JsonResponse({"error": {"code": "request_too_large"}}, status=413)
        return self.get_response(request)


class CrossSiteRequestGuardMiddleware:
    """Behind IAP the browser authenticates with a cookie, so a hostile page could make the
    browser send a state-changing request. Browsers label cross-site requests with
    Sec-Fetch-Site; refuse unsafe methods unless they come from this site."""

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.CAREPATH_AUTH_MODE == "iap" and request.method not in self.SAFE_METHODS:
            site = request.headers.get("Sec-Fetch-Site")
            if site is not None and site not in {"same-origin", "none"}:
                error = {"code": "cross_site_request", "message": "Cross-site request refused."}
                return JsonResponse({"error": error}, status=403)
        return self.get_response(request)


class WorkflowRateLimitMiddleware:
    """A small per-instance abuse brake; production can add Cloud Armor for global limits."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method != "POST" or not request.path.startswith("/api/v1/workflows"):
            return self.get_response(request)
        if settings.CAREPATH_AUTH_MODE == "iap":
            # IAP sets this header on every request it lets through (clients cannot bypass IAP),
            # and its JWT changes per request, so the account is the stable rate-limit key.
            credential = request.headers.get("X-Goog-Authenticated-User-Email", "anonymous")
        else:
            credential = request.headers.get("Authorization", "anonymous")
        identity = hashlib.sha256(credential.encode()).hexdigest()[:24]
        window = int(time.time() // 60)
        key = f"workflow-rate:{identity}:{window}"
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=70)
            count = 1
        if count > settings.CAREPATH_RATE_LIMIT_PER_MINUTE:
            response = JsonResponse(
                {"error": {"code": "rate_limited", "message": "Try again shortly."}},
                status=429,
            )
            response["Retry-After"] = "60"
            return response
        return self.get_response(request)


class ReleaseSecurityHeadersMiddleware:
    """Headers for the deliberately small first-party browser surface."""

    CSP = "; ".join(
        [
            "default-src 'self'",
            "script-src 'self'",
            "style-src 'self'",
            "img-src 'self' data:",
            "connect-src 'self'",
            "font-src 'self'",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["Content-Security-Policy"] = self.CSP
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        response["Cache-Control"] = "no-store"
        return response


class SyntheticDataBannerMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["X-CarePath-Data-Classification"] = "synthetic-only"
        return response
