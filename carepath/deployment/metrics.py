from django.conf import settings


def deployment_summary() -> dict:
    return {
        "active_environment": {
            "service_role": settings.CAREPATH_SERVICE_ROLE,
            "model_provider": "Vertex AI when MODEL_PROVIDER=vertex",
            "project_configured": bool(settings.GCP_PROJECT_ID),
            "region": settings.GCP_REGION,
        },
        "cheap_pass": {
            "purpose": "Lowest-cost portfolio deployment",
            "components": [
                "One combined Cloud Run service",
                "Vertex AI Flash-Lite with service-account authentication",
                "Secret Manager",
                "Cloud Logging and Monitoring APIs",
                "Ephemeral SQLite for non-durable demonstrations",
                "Budget thresholds at 50%, 90%, and 100%",
            ],
            "minimum_instances": 0,
            "always_on_resources": [],
            "terraform": "deploy/terraform/cheap",
        },
        "reference_pass": {
            "purpose": "Production-shaped, opt-in reference architecture",
            "components": [
                "Cloud Run frontend",
                "Cloud Run API",
                "Cloud Run ingestion worker",
                "Cloud Run MCP server",
                "Vertex AI Flash-Lite",
                "Cloud SQL PostgreSQL with pgvector migration",
                "Cloud Storage source-document bucket",
                "Pub/Sub ingestion topic, push subscription, and dead-letter topic",
                "Secret Manager",
                "Cloud Trace, Logging, Monitoring, and uptime check",
                "Dedicated IAM service accounts",
                "GCS Terraform remote state",
                "Budget thresholds",
            ],
            "minimum_instances": 0,
            "database_default": "disabled to avoid an always-on portfolio charge",
            "terraform": "deploy/terraform/full",
        },
        "deployment_flow": [
            "Authenticate with Application Default Credentials",
            "Create or select a fresh project and link billing by CLI",
            "Bootstrap the versioned remote-state bucket",
            "Terraform init, format check, validate, and first apply",
            "Build the application image with Cloud Build",
            "Apply the immutable image revision",
            "Optionally execute the database migration job",
            "Verify health and scale-to-zero outputs",
        ],
        "safety_defaults": {
            "cloud_run_minimum_instances": 0,
            "database_enabled_by_default": False,
            "public_storage": False,
            "secrets_in_container_environment_files": False,
            "terraform_state_versioned": True,
            "manual_console_steps": 0,
        },
        "commands": {
            "cheap": ".\\deploy\\scripts\\deploy-cheap.ps1 -ProjectId <id> -BillingAccount <id>",
            "full_safe": ".\\deploy\\scripts\\deploy-full.ps1 -ProjectId <id> -BillingAccount <id>",
            "full_with_database": (
                ".\\deploy\\scripts\\deploy-full.ps1 -ProjectId <id> "
                "-BillingAccount <id> -EnableDatabase"
            ),
            "destroy": (
                ".\\deploy\\scripts\\destroy-stack.ps1 -Pass <cheap|full> "
                "-ProjectId <id> -BillingAccount <id>"
            ),
        },
    }
