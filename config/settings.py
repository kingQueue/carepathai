from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, True),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1", "testserver"]),
)
environ.Env.read_env(BASE_DIR / ".env")

# Local development keeps disposable state beside the project. Hardened
# containers set this to /tmp because the application code is read-only.
CAREPATH_RUNTIME_DIR = Path(env("CAREPATH_RUNTIME_DIR", default=str(BASE_DIR)))

SECRET_KEY = env("DJANGO_SECRET_KEY", default="unsafe-local-development-key")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "carepath.apps.CarepathConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
] + ([] if DEBUG else ["whitenoise.middleware.WhiteNoiseMiddleware"]) + [
    "carepath.observability.middleware.CorrelationTracingMiddleware",
    "carepath.middleware.SyntheticDataBannerMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL", default=f"sqlite:///{CAREPATH_RUNTIME_DIR / 'db.sqlite3'}"
    )
}

AUTH_PASSWORD_VALIDATORS = []
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "carepath.exceptions.api_exception_handler",
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
}

# Stage 9 MCP defaults use the official in-process transport so one local Django process is
# sufficient. Set MCP_TRANSPORT=http and run ``python -m carepath.mcp.server`` to exercise the
# same server over deployable Streamable HTTP.
MCP_TRANSPORT = env("MCP_TRANSPORT", default="inprocess")
MCP_SERVER_HOST = env("MCP_SERVER_HOST", default="127.0.0.1")
MCP_SERVER_PORT = env.int("MCP_SERVER_PORT", default=8001)
MCP_SERVER_URL = env("MCP_SERVER_URL", default="http://127.0.0.1:8001/mcp")
MCP_SHARED_SECRET = env("MCP_SHARED_SECRET", default="carepath-local-demo-secret")
MCP_CLIENT_TIMEOUT_SECONDS = env.float("MCP_CLIENT_TIMEOUT_SECONDS", default=3.0)

# Local demonstration identities. In production these values must come from an identity provider;
# the client cannot submit roles or patient scopes in a request body.
CLINICIAN_DEMO_TOKEN = env("CLINICIAN_DEMO_TOKEN", default="clinician-demo-token")
COORDINATOR_DEMO_TOKEN = env("COORDINATOR_DEMO_TOKEN", default="coordinator-demo-token")
ADMINISTRATOR_DEMO_TOKEN = env("ADMINISTRATOR_DEMO_TOKEN", default="administrator-demo-token")
CAREPATH_DEMO_PRINCIPALS = {
    CLINICIAN_DEMO_TOKEN: {
        "actor_id": "demo-clinician",
        "roles": ["clinician"],
        "patient_ids": ["synthetic-001", "workflow-patient"],
    },
    COORDINATOR_DEMO_TOKEN: {
        "actor_id": "demo-coordinator",
        "roles": ["coordinator"],
        "patient_ids": ["synthetic-001", "workflow-patient"],
    },
    ADMINISTRATOR_DEMO_TOKEN: {
        "actor_id": "demo-administrator",
        "roles": ["administrator"],
        "patient_ids": ["*"],
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_sensitive": {"()": "carepath.security.redaction.RedactingFilter"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "filters": ["redact_sensitive"]}
    },
    "loggers": {
        "carepath": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

# Stage 12: traces are always retained locally for the dashboard. They are additionally sent to
# LangSmith only when both LANGSMITH_TRACING=true and LANGSMITH_API_KEY are configured.
LANGSMITH_TRACING = env.bool("LANGSMITH_TRACING", default=False)
LANGSMITH_API_KEY = env("LANGSMITH_API_KEY", default="")
LANGSMITH_PROJECT = env("LANGSMITH_PROJECT", default="carepath-stage12")
LANGSMITH_ENDPOINT = env("LANGSMITH_ENDPOINT", default="https://api.smith.langchain.com")
OBSERVABILITY_INJECT_DELAY_STEP = env("OBSERVABILITY_INJECT_DELAY_STEP", default="")
OBSERVABILITY_INJECT_DELAY_SECONDS = env.float(
    "OBSERVABILITY_INJECT_DELAY_SECONDS", default=2.0
)

# Stage 13: model selection and pricing are configuration, while the policy and ceilings are code.
COST_FLASH_LITE_MODEL = env("COST_FLASH_LITE_MODEL", default="gemini-3.1-flash-lite")
COST_STRONGER_MODEL = env("COST_STRONGER_MODEL", default="gemini-3.1-pro")
COST_MAX_RETRIEVED_CHUNKS = env.int("COST_MAX_RETRIEVED_CHUNKS", default=3)
COST_WORKFLOW_MAX_MODEL_CALLS = env.int("COST_WORKFLOW_MAX_MODEL_CALLS", default=6)
COST_WORKFLOW_MAX_TOTAL_TOKENS = env.int("COST_WORKFLOW_MAX_TOTAL_TOKENS", default=40000)
COST_WORKFLOW_MAX_USD = env.float("COST_WORKFLOW_MAX_USD", default=0.05)
COST_EVALUATION_SUITE_CEILING_USD = env.float(
    "COST_EVALUATION_SUITE_CEILING_USD", default=0.25
)
COST_EVALUATION_BATCH_SIZE = env.int("COST_EVALUATION_BATCH_SIZE", default=20)
# Estimates are deliberately configurable so price changes do not require a code release.
COST_FLASH_INPUT_PER_MILLION = env.float("COST_FLASH_INPUT_PER_MILLION", default=0.10)
COST_FLASH_OUTPUT_PER_MILLION = env.float("COST_FLASH_OUTPUT_PER_MILLION", default=0.40)
COST_STRONG_INPUT_PER_MILLION = env.float("COST_STRONG_INPUT_PER_MILLION", default=1.25)
COST_BATCH_DISCOUNT = env.float("COST_BATCH_DISCOUNT", default=0.50)

# Stage 14: Vertex AI uses Cloud Run's service-account identity (ADC), never an API key.
GCP_PROJECT_ID = env("GCP_PROJECT_ID", default="")
GCP_REGION = env("GCP_REGION", default="us-central1")
VERTEX_MODEL = env("VERTEX_MODEL", default=COST_FLASH_LITE_MODEL)
CAREPATH_SERVICE_ROLE = env("CAREPATH_SERVICE_ROLE", default="local")
SOURCE_DOCUMENT_BUCKET = env("SOURCE_DOCUMENT_BUCKET", default="")
