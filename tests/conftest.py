import os

import pytest
from django.core.cache import cache

# Test identities are explicit and cannot become production defaults. Set these before
# pytest-django initializes Django so a developer's local .env cannot alter test authorization.
os.environ["DJANGO_DEBUG"] = "true"
os.environ["CLINICIAN_DEMO_TOKEN"] = "test-only-clinician-token"
os.environ["COORDINATOR_DEMO_TOKEN"] = "test-only-coordinator-token"
os.environ["ADMINISTRATOR_DEMO_TOKEN"] = "test-only-administrator-token"
os.environ["MCP_INTERNAL_SECRET"] = "test-only-mcp-secret-1234"


@pytest.fixture(autouse=True)
def isolated_release_settings(settings):
    """Keep tests independent from ignored developer .env values and old static manifests."""
    settings.DEBUG = True
    cache.clear()  # the per-minute rate limit must not carry over between tests
    settings.STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    settings.CAREPATH_DEMO_PRINCIPALS = {
        "test-only-clinician-token": {
            "actor_id": "test-clinician",
            "roles": ["clinician"],
            "patient_ids": ["synthetic-001", "workflow-patient"],
        },
        "test-only-coordinator-token": {
            "actor_id": "test-coordinator",
            "roles": ["coordinator"],
            "patient_ids": ["synthetic-001", "workflow-patient"],
        },
        "test-only-administrator-token": {
            "actor_id": "test-administrator",
            "roles": ["administrator"],
            "patient_ids": ["*"],
        },
    }
