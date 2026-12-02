from django.urls import path

from carepath import views
from carepath.costs import views as cost_views
from carepath.deployment import views as deployment_views
from carepath.observability import views as observability_views

urlpatterns = [
    path("health", views.health, name="health"),
    path("mcp/discovery", views.mcp_discovery, name="mcp-discovery"),
    path("patients/<str:patient_id>", views.patient_detail, name="patient-detail"),
    path(
        "patients/<str:patient_id>/medications",
        views.patient_medications,
        name="patient-medications",
    ),
    path(
        "patients/<str:patient_id>/appointments",
        views.patient_appointments,
        name="patient-appointments",
    ),
    path(
        "patients/<str:patient_id>/observations",
        views.patient_observations,
        name="patient-observations",
    ),
    path("fhir/validate", views.fhir_validate, name="fhir-validate"),
    path("fhir/ingest", views.fhir_ingest, name="fhir-ingest"),
    path("search", views.search_view, name="search"),
    path("generate", views.generate_view, name="generate"),
    path(
        "security/documents/inspect",
        views.document_security_inspect,
        name="document-security-inspect",
    ),
    path(
        "observability/summary",
        observability_views.summary_api,
        name="observability-summary",
    ),
    path("costs/summary", cost_views.summary_api, name="cost-summary"),
    path("ingestion/jobs", views.ingestion_job, name="ingestion-job"),
    path("deployment/summary", deployment_views.summary_api, name="deployment-summary"),
    path("workflows", views.workflow_collection, name="workflow-collection"),
    path("workflows/<uuid:workflow_id>", views.workflow_detail, name="workflow-detail"),
    path(
        "workflows/<uuid:workflow_id>/resume",
        views.workflow_resume,
        name="workflow-resume",
    ),
    path("plans", views.plan_collection, name="plan-collection"),
    path("plans/<uuid:plan_id>", views.plan_detail, name="plan-detail"),
    path("plans/<uuid:plan_id>/approve", views.plan_approve, name="plan-approve"),
]
