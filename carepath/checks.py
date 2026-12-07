import base64

from django.conf import settings
from django.core.checks import Error, Tags, register


@register(Tags.security, deploy=True)
def carepath_secret_checks(app_configs, **kwargs):
    errors = []
    if settings.DEBUG:
        return errors
    insecure = {
        "unsafe-local-development-key",
        "local-mcp-secret-change-me",
        "test-only-clinician-token",
        "test-only-coordinator-token",
        "test-only-administrator-token",
    }
    configured = {settings.SECRET_KEY, settings.MCP_INTERNAL_SECRET}
    if settings.CAREPATH_AUTH_MODE == "demo":
        configured |= {
            settings.CLINICIAN_DEMO_TOKEN,
            settings.COORDINATOR_DEMO_TOKEN,
            settings.ADMINISTRATOR_DEMO_TOKEN,
        }
    elif settings.CAREPATH_AUTH_MODE == "iap":
        if not settings.IAP_AUDIENCE or not settings.CAREPATH_IAP_PRINCIPALS:
            errors.append(
                Error(
                    "IAP sign-in requires IAP_AUDIENCE and at least one enrolled principal.",
                    hint="Set IAP_AUDIENCE=/projects/NUMBER/locations/REGION/services/NAME "
                    "and CAREPATH_IAP_PRINCIPALS.",
                    id="carepath.E005",
                )
            )
        for email, record in settings.CAREPATH_IAP_PRINCIPALS.items():
            complete = isinstance(record, dict) and record.get("roles") and "patient_ids" in record
            if not complete:
                errors.append(
                    Error(f"IAP principal {email} needs roles and patient_ids.", id="carepath.E006")
                )
    else:
        errors.append(Error("CAREPATH_AUTH_MODE must be 'demo' or 'iap'.", id="carepath.E007"))
    if settings.CHECKPOINT_ENCRYPTION_KEY_B64.strip():
        try:
            checkpoint_key = base64.b64decode(
                settings.CHECKPOINT_ENCRYPTION_KEY_B64.strip(), validate=True
            )
        except ValueError:
            checkpoint_key = b""
        if len(checkpoint_key) != 32:
            errors.append(
                Error(
                    "CHECKPOINT_ENCRYPTION_KEY_B64 must be a 32-byte base64 key.",
                    id="carepath.E008",
                )
            )
    if insecure.intersection(configured):
        errors.append(
            Error(
                "Production cannot use CarePath's local demonstration secrets.",
                hint=(
                    "Set Django, MCP, and demo identity secrets through environment variables "
                    "or replace demo auth with an identity provider."
                ),
                id="carepath.E001",
            )
        )
    document_key = settings.DISCHARGE_DOCUMENT_KEK_B64.strip()
    try:
        decoded_key = base64.b64decode(document_key, validate=True)
    except ValueError:
        decoded_key = b""
    if len(decoded_key) != 32:
        errors.append(
            Error(
                "Production discharge-document encryption requires a 32-byte base64 key.",
                hint=(
                    "Set DISCHARGE_DOCUMENT_KEK_B64 from a versioned secret manager value; "
                    "do not commit the key."
                ),
                id="carepath.E002",
            )
        )
    if settings.POLICY_SOURCE_BACKEND == "gcs" and not settings.SOURCE_DOCUMENT_BUCKET:
        errors.append(
            Error(
                "GCS policy retrieval requires SOURCE_DOCUMENT_BUCKET.",
                hint="Set the private bucket name without a gs:// prefix.",
                id="carepath.E003",
            )
        )
    if settings.POLICY_SOURCE_BACKEND not in {"local", "gcs"}:
        errors.append(
            Error(
                "POLICY_SOURCE_BACKEND must be 'local' or 'gcs'.",
                id="carepath.E004",
            )
        )
    return errors
