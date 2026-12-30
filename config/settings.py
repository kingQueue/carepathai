import json
from pathlib import Path

import environ

from carepath.fhir.synthea import DEMO_PATIENT_ID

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
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "carepath.apps.CarepathConfig",
]

MIDDLEWARE = (
    [
        "django.middleware.security.SecurityMiddleware",
    ]
    + ([] if DEBUG else ["whitenoise.middleware.WhiteNoiseMiddleware"])
    + [
        "carepath.middleware.RequestSizeLimitMiddleware",
        "carepath.middleware.ReleaseSecurityHeadersMiddleware",
        "carepath.middleware.CrossSiteRequestGuardMiddleware",
        "carepath.middleware.WorkflowRateLimitMiddleware",
        "carepath.observability.middleware.CorrelationTracingMiddleware",
        "carepath.middleware.SyntheticDataBannerMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.messages.middleware.MessageMiddleware",
        "django.middleware.clickjacking.XFrameOptionsMiddleware",
    ]
)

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
    "default": env.db("DATABASE_URL", default=f"sqlite:///{CAREPATH_RUNTIME_DIR / 'db.sqlite3'}")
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

# MCP is always a separate service. Cloud Run uses a Google-signed ID token in the HTTP
# Authorization header plus a Secret Manager-backed application-layer secret in MCP metadata.
MCP_TRANSPORT = "http"
MCP_SERVER_URL = env("MCP_SERVER_URL", default="http://127.0.0.1:8001/mcp")
MCP_AUTH_MODE = env("MCP_AUTH_MODE", default="internal")
MCP_AUDIENCE = env("MCP_AUDIENCE", default="")
MCP_INTERNAL_SECRET = env("MCP_INTERNAL_SECRET", default="local-mcp-secret-change-me")
MCP_CLIENT_TIMEOUT_SECONDS = env.float("MCP_CLIENT_TIMEOUT_SECONDS", default=3.0)
# Cloud: the CarePath service-account email; MCP calls then carry an IAM-signed actor assertion.
MCP_ACTOR_ASSERTION_SIGNER = env("MCP_ACTOR_ASSERTION_SIGNER", default="")

# Local demonstration identities. In production these values must come from an identity provider;
# the client cannot submit roles or patient scopes in a request body.
CLINICIAN_DEMO_TOKEN = env("CLINICIAN_DEMO_TOKEN", default="test-only-clinician-token")
COORDINATOR_DEMO_TOKEN = env("COORDINATOR_DEMO_TOKEN", default="test-only-coordinator-token")
ADMINISTRATOR_DEMO_TOKEN = env("ADMINISTRATOR_DEMO_TOKEN", default="test-only-administrator-token")
CAREPATH_DEMO_PRINCIPALS = {
    CLINICIAN_DEMO_TOKEN: {
        "actor_id": "demo-clinician",
        "roles": ["clinician"],
        "patient_ids": [DEMO_PATIENT_ID, "synthetic-001", "workflow-patient"],
    },
    COORDINATOR_DEMO_TOKEN: {
        "actor_id": "demo-coordinator",
        "roles": ["coordinator"],
        "patient_ids": [DEMO_PATIENT_ID, "synthetic-001", "workflow-patient"],
    },
    ADMINISTRATOR_DEMO_TOKEN: {
        "actor_id": "demo-administrator",
        "roles": ["administrator"],
        "patient_ids": ["*"],
    },
}

# Cloud sign-in. "demo" (the local default) uses the bearer tokens above. "iap" trusts only a
# verified Identity-Aware Proxy assertion and maps enrolled Google accounts to principals:
# CAREPATH_IAP_PRINCIPALS='{"person@example.com":
#     {"roles": ["clinician"], "patient_ids": ["synthetic-001"]}}'
CAREPATH_AUTH_MODE = env("CAREPATH_AUTH_MODE", default="demo").strip().lower()
IAP_AUDIENCE = env("IAP_AUDIENCE", default="")
CAREPATH_IAP_PRINCIPALS = {
    email.strip().lower(): record
    for email, record in json.loads(env("CAREPATH_IAP_PRINCIPALS", default="{}")).items()
}
# Per-principal daily ceiling on new workflows (0 disables; cloud sets it). Counts are per
# instance, so keep the Cloud Run service at one instance for an exact ceiling.
CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL = env.int(
    "CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL", default=0
)
# Cloud: also write each audit event as a structured log line for the retained audit log bucket.
AUDIT_LOG_EXPORT = env.bool("AUDIT_LOG_EXPORT", default=False)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact_sensitive": {"()": "carepath.security.redaction.RedactingFilter"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact_sensitive"]}},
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
OBSERVABILITY_INJECT_DELAY_SECONDS = env.float("OBSERVABILITY_INJECT_DELAY_SECONDS", default=2.0)
# Google Cloud observability (carepath/observability/cloud.py). Off locally; the cloud stack
# exports spans to Cloud Trace and writes one structured log line per span for log-based metrics.
CLOUD_TRACE_ENABLED = env.bool("CLOUD_TRACE_ENABLED", default=False)
CLOUD_TRACE_SERVICE_NAME = env("CLOUD_TRACE_SERVICE_NAME", default="carepath-demo")
SPAN_LOG_EXPORT = env.bool("SPAN_LOG_EXPORT", default=False)
# Inference logs (carepath/observability/inference_log.py). Blank bucket = encrypted local rows
# only. The bucket receives only answers an administrator approved for training.
INFERENCE_LOG_BUCKET = env("INFERENCE_LOG_BUCKET", default="")
INFERENCE_LOG_SOURCE = env("INFERENCE_LOG_SOURCE", default="local")
# The model checks each of its answers and answers once more when it finds a real problem. The
# extra calls have their own ceilings, so they can never use up the workflow's budget.
INFERENCE_SELF_CHECK = env.bool("INFERENCE_SELF_CHECK", default=False)
COST_SELF_CHECK_MAX_MODEL_CALLS = env.int("COST_SELF_CHECK_MAX_MODEL_CALLS", default=14)
COST_SELF_CHECK_MAX_TOTAL_TOKENS = env.int("COST_SELF_CHECK_MAX_TOTAL_TOKENS", default=200000)
COST_SELF_CHECK_MAX_USD = env.float("COST_SELF_CHECK_MAX_USD", default=0.09)
# Free-form administrator prompts allowed on one workflow.
CUSTOM_PROMPTS_PER_WORKFLOW = env.int("CUSTOM_PROMPTS_PER_WORKFLOW", default=10)
# Release gate (carepath/evaluation/release_gate.py): the Vertex AI Gen AI evaluation service
# location and judge model (blank = the service's default judge), the BigQuery table for results
# (project.dataset.table, blank = no upload) and the release being evaluated.
EVAL_VERTEX_LOCATION = env("EVAL_VERTEX_LOCATION", default="global")
EVAL_JUDGE_MODEL = env("EVAL_JUDGE_MODEL", default="")
EVAL_BQ_TABLE = env("EVAL_BQ_TABLE", default="")
RELEASE_ID = env("RELEASE_ID", default="local")
# When fewer than this percentage of the gate's documents pass, the run snapshots the approved
# training data (carepath/training/retrain.py). 0 = off. It never starts a billed job by itself.
RETRAIN_BELOW_PERCENT = env.float("RETRAIN_BELOW_PERCENT", default=80.0)

# Stage 13: model selection and pricing are configuration, while the policy and ceilings are code.
COST_FLASH_LITE_MODEL = env("COST_FLASH_LITE_MODEL", default="gemini-3.1-flash-lite")
COST_STRONGER_MODEL = env("COST_STRONGER_MODEL", default="gemini-3.1-pro")
COST_MAX_RETRIEVED_CHUNKS = env.int("COST_MAX_RETRIEVED_CHUNKS", default=3)
# Policy sections added because of the patient's age, medications or conditions.
COST_MAX_PATIENT_POLICY_CHUNKS = env.int("COST_MAX_PATIENT_POLICY_CHUNKS", default=12)
# Six steps, one best practice, and one revised plan with its second safety review.
COST_WORKFLOW_MAX_MODEL_CALLS = env.int("COST_WORKFLOW_MAX_MODEL_CALLS", default=9)
COST_WORKFLOW_MAX_TOTAL_TOKENS = env.int("COST_WORKFLOW_MAX_TOTAL_TOKENS", default=150000)
# Largest single prompt (instructions and input together), checked before every model call. The
# longest real ones were about 13,500 tokens for the self-check, 11,400 for the document writer and
# 450 for the coordinator. The tighter limits cover steps whose input is mostly typed or fixed text.
MAX_PROMPT_TOKENS = env.int("MAX_PROMPT_TOKENS", default=24000)
MAX_PROMPT_TOKENS_BY_ROLE = {
    "coordinator": min(2000, MAX_PROMPT_TOKENS),
    "evidence_researcher": min(12000, MAX_PROMPT_TOKENS),
    "best_practice_writer": min(8000, MAX_PROMPT_TOKENS),
}
COST_WORKFLOW_MAX_USD = env.float("COST_WORKFLOW_MAX_USD", default=0.09)
COST_EVALUATION_SUITE_CEILING_USD = env.float("COST_EVALUATION_SUITE_CEILING_USD", default=0.25)
COST_EVALUATION_BATCH_SIZE = env.int("COST_EVALUATION_BATCH_SIZE", default=20)
# Estimates are deliberately configurable so price changes do not require a code release.
# These are the standard prices of Gemini 3.1 Flash-Lite at the global endpoint. The workflow
# calls it directly, so the half-price batch rate does not apply.
COST_FLASH_INPUT_PER_MILLION = env.float("COST_FLASH_INPUT_PER_MILLION", default=0.25)
COST_FLASH_OUTPUT_PER_MILLION = env.float("COST_FLASH_OUTPUT_PER_MILLION", default=1.50)
COST_STRONG_INPUT_PER_MILLION = env.float("COST_STRONG_INPUT_PER_MILLION", default=1.25)
COST_BATCH_DISCOUNT = env.float("COST_BATCH_DISCOUNT", default=0.50)

# Stage 14: Vertex AI uses Cloud Run's service-account identity (ADC), never an API key.
GCP_PROJECT_ID = env("GCP_PROJECT_ID", default="")
GCP_REGION = env("GCP_REGION", default="global")
VERTEX_MODEL = env("VERTEX_MODEL", default=COST_FLASH_LITE_MODEL)
CAREPATH_SERVICE_ROLE = env("CAREPATH_SERVICE_ROLE", default="local")
SOURCE_DOCUMENT_BUCKET = env("SOURCE_DOCUMENT_BUCKET", default="")
POLICY_SOURCE_BACKEND = env("POLICY_SOURCE_BACKEND", default="local").strip().lower()
POLICY_DOCUMENT_PREFIX = env("POLICY_DOCUMENT_PREFIX", default="policies/")
POLICY_MAX_DOCUMENTS = env.int("POLICY_MAX_DOCUMENTS", default=100)
POLICY_MAX_DOCUMENT_BYTES = env.int("POLICY_MAX_DOCUMENT_BYTES", default=1_000_000)
POLICY_CACHE_TTL_SECONDS = env.int("POLICY_CACHE_TTL_SECONDS", default=300)
# Policy retrieval ranking (packages/retrieval/semantic.py): "bm25" (default, offline) or "hybrid",
# which adds Vertex AI embeddings and merges both rankings. Hybrid falls back to BM25 when
# Vertex AI is unavailable. Semantic matches below the similarity floor are ignored.
RETRIEVAL_MODE = env("RETRIEVAL_MODE", default="bm25").strip().lower()
EMBEDDING_MODEL = env("EMBEDDING_MODEL", default="gemini-embedding-001")
EMBEDDING_DIMENSIONS = env.int("EMBEDDING_DIMENSIONS", default=768)
RETRIEVAL_MIN_SIMILARITY = env.float("RETRIEVAL_MIN_SIMILARITY", default=0.6)

# Final discharge JSON is encrypted in the application before database persistence. Local DEBUG
# derives a disposable key from DJANGO_SECRET_KEY; production must supply a versioned 32-byte key
# through Secret Manager/KMS and run on covered services under the organization's BAA.
DISCHARGE_DOCUMENT_KEK_B64 = env("DISCHARGE_DOCUMENT_KEK_B64", default="")
# Workflow checkpoints hold patient summaries, medications and requests. When this 32-byte base64
# key is set (cloud), LangGraph encrypts every checkpoint with AES-GCM; empty keeps local plaintext.
CHECKPOINT_ENCRYPTION_KEY_B64 = env("CHECKPOINT_ENCRYPTION_KEY_B64", default="")
# Cloud DLP inspection of generated best practices before they are stored ("off" locally).
BEST_PRACTICE_DLP = env("BEST_PRACTICE_DLP", default="off").strip().lower()
DISCHARGE_DOCUMENT_KEY_VERSION = env("DISCHARGE_DOCUMENT_KEY_VERSION", default="local-v1")

# OWASP-aligned production defaults. TLS is terminated by Cloud Run, which supplies the
# forwarded-proto header. Local DEBUG mode deliberately avoids HTTPS-only cookies and redirects.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=not DEBUG)
SESSION_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Strict"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=31536000 if not DEBUG else 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG
SECURE_HSTS_PRELOAD = not DEBUG
DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
CAREPATH_RATE_LIMIT_PER_MINUTE = env.int("CAREPATH_RATE_LIMIT_PER_MINUTE", default=30)
