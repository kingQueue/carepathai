from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings


class AuthenticationError(PermissionError):
    pass


class AuthorizationError(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    actor_id: str
    roles: frozenset[str]
    patient_ids: frozenset[str]

    def can_access_patient(self, patient_id: str) -> bool:
        return (
            "administrator" in self.roles
            or "*" in self.patient_ids
            or patient_id in self.patient_ids
        )


IAP_CERTS_URL = "https://www.gstatic.com/iap/verify/public_key"
IAP_ISSUER = "https://cloud.google.com/iap"


def _verify_iap_assertion(assertion: str) -> dict:
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    return id_token.verify_token(
        assertion, Request(), audience=settings.IAP_AUDIENCE, certs_url=IAP_CERTS_URL
    )


def _authenticate_iap(request) -> Principal:
    """Cloud mode: Identity-Aware Proxy signs in the person; the app verifies IAP's JWT
    (never a header a client could forge) and maps the Google account to a principal."""
    assertion = request.headers.get("X-Goog-IAP-JWT-Assertion", "")
    if not assertion:
        raise AuthenticationError("Sign in through Identity-Aware Proxy.")
    try:
        claims = _verify_iap_assertion(assertion)
    except Exception as exc:  # malformed, expired, wrong audience or wrong signer
        raise AuthenticationError("The IAP assertion is invalid.") from exc
    if claims.get("iss") != IAP_ISSUER:
        raise AuthenticationError("The IAP assertion has an unexpected issuer.")
    email = str(claims.get("email", "")).strip().lower()
    record = settings.CAREPATH_IAP_PRINCIPALS.get(email)
    if not email or not record:
        raise AuthenticationError("This Google account is not enrolled in CarePath.")
    return Principal(
        record.get("actor_id") or email,
        frozenset(record["roles"]),
        frozenset(record["patient_ids"]),
    )


def authenticate_request(request) -> Principal:
    if settings.CAREPATH_AUTH_MODE == "iap":
        return _authenticate_iap(request)
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        raise AuthenticationError("A Bearer token is required.")
    token = header.removeprefix("Bearer ").strip()
    record = settings.CAREPATH_DEMO_PRINCIPALS.get(token)
    if not record:
        raise AuthenticationError("The Bearer token is invalid.")
    return Principal(
        record["actor_id"], frozenset(record["roles"]), frozenset(record["patient_ids"])
    )


def require_patient_access(principal: Principal, patient_id: str) -> None:
    if not principal.can_access_patient(patient_id):
        raise AuthorizationError("This actor is not authorized for the requested patient.")


def require_role(principal: Principal, *roles: str) -> None:
    if not principal.roles.intersection(roles) and "administrator" not in principal.roles:
        raise AuthorizationError("This actor does not have the required role.")
