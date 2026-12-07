"""Cloud DLP inspection for text that leaves a workflow and is reused later.

Generated best practices are stored in a shared FHIR store and shown in later workflows, so the
cloud deployment inspects them with Sensitive Data Protection (Cloud DLP) and fails closed. Local
development keeps the deterministic checks only (BEST_PRACTICE_DLP=off)."""

from __future__ import annotations

from django.conf import settings

INFO_TYPES = [
    "PERSON_NAME",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "DATE_OF_BIRTH",
    "STREET_ADDRESS",
    "US_SOCIAL_SECURITY_NUMBER",
    "US_HEALTHCARE_NPI",
    "MEDICAL_RECORD_NUMBER",
    "PASSPORT",
    "CREDIT_CARD_NUMBER",
]


class SensitiveDataFound(ValueError):
    pass


def _session():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    return AuthorizedSession(credentials)


def require_no_sensitive_data(text: str, *, session=None) -> None:
    """Raise unless Cloud DLP finds no likely identifiers. Errors also fail closed."""
    if settings.BEST_PRACTICE_DLP != "gcp":
        return
    if not settings.GCP_PROJECT_ID:
        raise SensitiveDataFound("Cloud DLP inspection requires GCP_PROJECT_ID.")
    session = session or _session()
    url = (
        "https://dlp.googleapis.com/v2/projects/"
        f"{settings.GCP_PROJECT_ID}/locations/global/content:inspect"
    )
    body = {
        "item": {"value": text[:50_000]},
        "inspectConfig": {
            "infoTypes": [{"name": name} for name in INFO_TYPES],
            "minLikelihood": "LIKELY",
            "includeQuote": False,
            "limits": {"maxFindingsPerRequest": 10},
        },
    }
    try:
        response = session.post(url, json=body, timeout=10)
        response.raise_for_status()
        findings = response.json().get("result", {}).get("findings", [])
    except Exception as exc:
        raise SensitiveDataFound("Sensitive-data inspection failed; nothing was stored.") from exc
    if findings:
        kinds = sorted({f.get("infoType", {}).get("name", "UNKNOWN") for f in findings})
        raise SensitiveDataFound(
            "Best practice withheld: it appears to contain " + ", ".join(kinds) + "."
        )
