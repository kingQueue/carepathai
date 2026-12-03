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
    configured = {
        settings.SECRET_KEY,
        settings.MCP_INTERNAL_SECRET,
        settings.CLINICIAN_DEMO_TOKEN,
        settings.COORDINATOR_DEMO_TOKEN,
        settings.ADMINISTRATOR_DEMO_TOKEN,
    }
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
    return errors
