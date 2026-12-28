import hashlib
import json
import time
from io import BytesIO

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from pydantic import ValidationError as PydanticValidationError
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from carepath.costs.policy import CostLimitExceeded
from carepath.documents.pdf import render_discharge_pdf
from carepath.documents.service import load_document_payload
from carepath.fhir.importer import ingest_fhir_payload
from carepath.fhir.synthea import DEMO_PATIENT_ID
from carepath.fhir.validator import FHIRValidationError, FHIRValidator
from carepath.generation.schemas import GenerationRequest
from carepath.generation.service import run_grounded_generation
from carepath.ingestion.cloud import process_storage_event
from carepath.models import (
    DischargeDocument,
    DischargePlan,
    InferenceLog,
    Patient,
    WorkflowRun,
)
from carepath.security.audit import record_audit
from carepath.security.authorization import (
    AuthenticationError,
    AuthorizationError,
    authenticate_request,
    require_patient_access,
    require_role,
)
from carepath.security.prompt_injection import (
    UnsafeInputError,
    require_safe_input,
    scan_untrusted_document,
)
from carepath.serializers import (
    AppointmentSerializer,
    DischargePlanSerializer,
    MedicationSerializer,
    ObservationSerializer,
    PatientSerializer,
    PlanApprovalSerializer,
    PlanCreateSerializer,
    SearchRequestSerializer,
)
from carepath.services import create_placeholder_plan
from carepath.workflows.activity import serialize_activity
from carepath.workflows.feedback import (
    CustomPromptLimitError,
    FeedbackLockedError,
    FeedbackNotReadyError,
    list_steps,
    run_custom_prompt,
    serialize_step,
    submit_feedback,
)
from carepath.workflows.model import PromptTooLongError, WorkflowModelError
from carepath.workflows.schemas import (
    CustomPromptRequest,
    InferenceFeedbackRequest,
    ResumeWorkflowRequest,
    StartWorkflowRequest,
)
from carepath.workflows.service import (
    WorkflowBusyError,
    create_workflow,
    resume_workflow,
    run_automatically,
    serialize_workflow,
)
from packages.retrieval.service import get_retrieval_engine

# ---------------------------------------------------------------------------
# Output schema prefill — shown in the web form
# ---------------------------------------------------------------------------
_OUTPUT_SCHEMA_PREFILL = json.dumps(
    {
        "summary": "...",
        "recommended_actions": [
            {
                "action": "...",
                "reason": "...",
                "citations": ["[HVHS-DOC-001 §1.1]"],
            }
        ],
        "uncertainties": [],
        "requires_human_review": True,
    },
    indent=2,
)


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["POST"])
def ingestion_job(request):
    """Receive an IAM-authenticated Pub/Sub push message in the ingestion service."""
    if settings.CAREPATH_SERVICE_ROLE not in {"ingestion", "local"}:
        return Response(
            {"error": {"code": "wrong_service_role", "detail": "Ingestion is isolated."}},
            status=403,
        )
    try:
        result = process_storage_event(request.data)
    except (ValueError, PydanticValidationError) as exc:
        return Response(
            {"error": {"code": "invalid_ingestion_job", "detail": str(exc)}}, status=400
        )
    record_audit(
        event_type="ingestion.document",
        actor_id="pubsub-ingestion-worker",
        outcome="allowed" if result["accepted"] else "denied",
        reason=result["reason"],
        metadata={key: value for key, value in result.items() if key != "content_hash"},
    )
    return Response(result, status=200 if result["accepted"] else 422)


@api_view(["GET"])
def patient_detail(request, patient_id: str):
    patient = get_object_or_404(Patient, pk=patient_id, is_synthetic=True)
    return Response(PatientSerializer(patient).data)


@api_view(["GET"])
def patient_medications(request, patient_id: str):
    patient = get_object_or_404(Patient, pk=patient_id, is_synthetic=True)
    return Response(
        {
            "patient_id": patient.id,
            "items": MedicationSerializer(patient.medications, many=True).data,
        }
    )


@api_view(["GET"])
def patient_appointments(request, patient_id: str):
    patient = get_object_or_404(Patient, pk=patient_id, is_synthetic=True)
    return Response(
        {
            "patient_id": patient.id,
            "items": AppointmentSerializer(patient.appointments, many=True).data,
        }
    )


@api_view(["GET"])
def patient_observations(request, patient_id: str):
    patient = get_object_or_404(Patient, pk=patient_id, is_synthetic=True)
    return Response(
        {
            "patient_id": patient.id,
            "items": ObservationSerializer(patient.observations, many=True).data,
        }
    )


@api_view(["POST"])
def fhir_validate(request):
    """Validates an external FHIR resource or Bundle without writing to the database."""
    result = FHIRValidator().validate(request.data)
    response_data = {
        "is_valid": result.is_valid,
        "errors": [err.to_dict() for err in result.errors],
        "warnings": result.warnings,
    }
    status_code = status.HTTP_200_OK if result.is_valid else status.HTTP_400_BAD_REQUEST
    return Response(response_data, status=status_code)


@api_view(["POST"])
def fhir_ingest(request):
    """Validates, converts, and ingests an external FHIR resource or Bundle.

    Returns structured validation errors if the payload is malformed without crashing the service.
    """
    try:
        patients = ingest_fhir_payload(request.data, validate=True)
        return Response(
            {
                "status": "ingested",
                "patients_count": len(patients),
                "patient_ids": [p.id for p in patients],
                "message": f"Successfully ingested {len(patients)} patient record(s).",
            },
            status=status.HTTP_201_CREATED,
        )
    except FHIRValidationError as exc:
        return Response(
            {
                "error": {
                    "status": 400,
                    "code": exc.default_code,
                    "detail": [err.to_dict() for err in exc.errors] if exc.errors else exc.message,
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


@api_view(["POST"])
def plan_collection(request):
    serializer = PlanCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    patient = Patient.objects.get(pk=serializer.validated_data["patient_id"])
    plan = create_placeholder_plan(
        patient=patient,
        request_text=serializer.validated_data["request_text"],
    )
    return Response(DischargePlanSerializer(plan).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
def plan_detail(request, plan_id):
    plan = get_object_or_404(DischargePlan.objects.select_related("patient"), pk=plan_id)
    return Response(DischargePlanSerializer(plan).data)


@api_view(["POST"])
@transaction.atomic
def plan_approve(request, plan_id):
    approval = PlanApprovalSerializer(data=request.data)
    approval.is_valid(raise_exception=True)
    plan = get_object_or_404(DischargePlan.objects.select_for_update(), pk=plan_id)
    if plan.status == DischargePlan.Status.APPROVED:
        return Response(
            {
                "error": {
                    "status": 409,
                    "code": "already_approved",
                    "detail": "Plan is already approved.",
                }
            },
            status=status.HTTP_409_CONFLICT,
        )
    plan.status = DischargePlan.Status.APPROVED
    plan.approved_by = approval.validated_data["approved_by"]
    plan.approved_at = timezone.now()
    plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    return Response(DischargePlanSerializer(plan).data)


def generate_form(request):
    """Render the interactive web form for grounded generation (GET)."""
    return render(
        request,
        "carepath/generate_form.html",
        {"output_schema_json": _OUTPUT_SCHEMA_PREFILL},
    )


def workflow_form(request):
    """Render the Stage 8 human-in-the-loop workflow interface."""
    return render(
        request,
        "carepath/workflow.html",
        {"demo_patient_id": DEMO_PATIENT_ID, "auth_mode": settings.CAREPATH_AUTH_MODE},
    )


def _authentication_failure(exc: AuthenticationError) -> Response:
    response = Response(
        {"error": {"status": 401, "code": "authentication_required", "detail": str(exc)}},
        status=status.HTTP_401_UNAUTHORIZED,
    )
    response["WWW-Authenticate"] = 'Bearer realm="carepath"'
    return response


def _within_daily_workflow_cap(actor_id: str) -> bool:
    """Spend brake: each principal may start a bounded number of model-backed workflows a day."""
    ceiling = settings.CAREPATH_DAILY_WORKFLOWS_PER_PRINCIPAL
    if ceiling <= 0:
        return True
    day = time.strftime("%Y-%m-%d", time.gmtime())
    key = "workflow-daily:" + hashlib.sha256(f"{actor_id}:{day}".encode()).hexdigest()[:32]
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=26 * 3600)
        count = 1
    return count <= ceiling


@api_view(["POST"])
def workflow_collection(request):
    try:
        payload = StartWorkflowRequest.model_validate(request.data)
    except PydanticValidationError as exc:
        return Response(
            {
                "error": {
                    "status": 400,
                    "code": "invalid_workflow_request",
                    "detail": exc.errors(include_url=False),
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        principal = authenticate_request(request)
        require_patient_access(principal, payload.patient_id)
    except AuthenticationError as exc:
        record_audit(
            event_type="workflow.authentication",
            actor_id="anonymous",
            patient_id=payload.patient_id,
            outcome="denied",
            reason=str(exc),
        )
        return _authentication_failure(exc)
    except AuthorizationError as exc:
        record_audit(
            event_type="workflow.authorization",
            actor_id="anonymous",
            patient_id=payload.patient_id,
            outcome="denied",
            reason=str(exc),
        )
        return Response(
            {"error": {"status": 403, "code": "forbidden", "detail": str(exc)}}, status=403
        )
    try:
        care_request = require_safe_input(payload.request, "The request")
    except UnsafeInputError as exc:
        record_audit(
            event_type="workflow.unsafe_input",
            actor_id=principal.actor_id,
            roles=principal.roles,
            patient_id=payload.patient_id,
            outcome="denied",
            reason="The request contained instruction-like wording.",
        )
        return _error(422, "unsafe_request", str(exc))
    if not _within_daily_workflow_cap(principal.actor_id):
        record_audit(
            event_type="workflow.daily_cap",
            actor_id=principal.actor_id,
            roles=principal.roles,
            patient_id=payload.patient_id,
            outcome="denied",
            reason="Daily workflow ceiling reached.",
        )
        response = Response(
            {
                "error": {
                    "status": 429,
                    "code": "daily_limit_reached",
                    "detail": "The daily workflow limit for this account was reached.",
                }
            },
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )
        response["Retry-After"] = "3600"
        return response
    run = create_workflow(
        patient_id=payload.patient_id,
        request=care_request,
        actor_id=principal.actor_id,
        actor_roles=principal.roles,
    )
    record_audit(
        event_type="workflow.created",
        actor_id=principal.actor_id,
        roles=principal.roles,
        patient_id=payload.patient_id,
        trace_id=str(run.id),
    )
    return Response(
        serialize_workflow(run, viewer_roles=principal.roles), status=status.HTTP_201_CREATED
    )


@api_view(["GET"])
def workflow_detail(request, workflow_id):
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return _authentication_failure(exc)
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        require_patient_access(principal, run.patient_id)
        if principal.actor_id != run.actor_id and "administrator" not in principal.roles:
            raise AuthorizationError("Only the workflow owner or an administrator may view it.")
    except AuthorizationError:
        # Do not confirm whether an inaccessible workflow ID exists.
        return Response({"error": {"status": 404, "code": "not_found"}}, status=404)
    return Response(serialize_workflow(run, viewer_roles=principal.roles))


@api_view(["GET"])
def workflow_document(request, workflow_id):
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return _authentication_failure(exc)
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        require_patient_access(principal, run.patient_id)
        if principal.actor_id != run.actor_id and "administrator" not in principal.roles:
            raise AuthorizationError("Only the workflow owner or an administrator may download it.")
    except AuthorizationError:
        return Response({"error": {"status": 404, "code": "not_found"}}, status=404)
    document = get_object_or_404(DischargeDocument, workflow=run)
    payload = load_document_payload(document)
    pdf = render_discharge_pdf(payload)
    record_audit(
        event_type="discharge_document.downloaded",
        actor_id=principal.actor_id,
        roles=principal.roles,
        patient_id=run.patient_id,
        trace_id=str(run.id),
        metadata={"document_id": str(document.id)},
    )
    response = FileResponse(
        BytesIO(pdf),
        content_type="application/pdf",
        as_attachment=True,
        filename=f"carepath-discharge-{run.id}.pdf",
    )
    response["Cache-Control"] = "no-store, private"
    response["Pragma"] = "no-cache"
    return response


@api_view(["POST"])
def workflow_resume(request, workflow_id):
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return _authentication_failure(exc)
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        require_patient_access(principal, run.patient_id)
        if principal.actor_id != run.actor_id and "administrator" not in principal.roles:
            raise AuthorizationError("Only the workflow owner or an administrator may resume it.")
        payload = ResumeWorkflowRequest.model_validate(request.data)
        run = resume_workflow(
            run=run,
            action=payload.action,
            edited_value=payload.edited_value,
            confirm_write=payload.confirm_write,
        )
        record_audit(
            event_type="workflow.resumed",
            actor_id=principal.actor_id,
            roles=principal.roles,
            patient_id=run.patient_id,
            trace_id=str(run.id),
            metadata={"checkpoint": run.checkpoint_json.get("checkpoint", "completed")},
        )
    except AuthorizationError as exc:
        record_audit(
            event_type="workflow.authorization",
            actor_id="anonymous",
            patient_id=run.patient_id,
            outcome="denied",
            reason=str(exc),
            trace_id=str(run.id),
        )
        return Response({"error": {"status": 404, "code": "not_found"}}, status=404)
    except PydanticValidationError as exc:
        return Response(
            {
                "error": {
                    "status": 400,
                    "code": "invalid_resume_request",
                    "detail": exc.errors(include_url=False),
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    except STEP_ERRORS as exc:
        return _step_error(exc)
    return Response(serialize_workflow(run, viewer_roles=principal.roles))


def _error(http_status: int, code: str, detail) -> Response:
    return Response(
        {"error": {"status": http_status, "code": code, "detail": detail}}, status=http_status
    )


STEP_ERRORS = (WorkflowBusyError, ValueError, WorkflowModelError, CostLimitExceeded)


def _step_error(exc: Exception) -> Response:
    if isinstance(exc, WorkflowBusyError):
        return _error(409, "workflow_busy", str(exc))
    if isinstance(exc, PromptTooLongError):
        return _error(413, "prompt_too_long", str(exc))
    if isinstance(exc, WorkflowModelError):
        return _error(502, "local_model_error", str(exc))
    if isinstance(exc, CostLimitExceeded):
        return _error(429, "workflow_cost_budget_exceeded", str(exc))
    return _error(422, "invalid_checkpoint_edit", str(exc))


def _own_workflow(request, workflow_id) -> tuple:
    """(principal, run, None) for the owner or an administrator, else (None, None, response)."""
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return None, None, _authentication_failure(exc)
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        require_patient_access(principal, run.patient_id)
        if principal.actor_id != run.actor_id and "administrator" not in principal.roles:
            raise AuthorizationError("Only the workflow owner or an administrator may use it.")
    except AuthorizationError as exc:
        record_audit(
            event_type="workflow.authorization",
            actor_id=principal.actor_id,
            roles=principal.roles,
            patient_id=run.patient_id,
            outcome="denied",
            reason=str(exc),
            trace_id=str(run.id),
        )
        # Do not confirm whether an inaccessible workflow ID exists.
        return None, None, Response({"error": {"status": 404, "code": "not_found"}}, status=404)
    return principal, run, None


# Below the 360 s limit of Cloud Run and gunicorn, with room for the stage that is running.
AUTOMATIC_REQUEST_SECONDS = 150


@api_view(["POST"])
def workflow_automatic(request, workflow_id):
    """Run every remaining stage without review steps. A run that needs longer than one request
    comes back as "waiting"; the caller posts again and it goes on from there."""
    principal, run, failure = _own_workflow(request, workflow_id)
    if failure:
        return failure
    if run.status == WorkflowRun.Status.RUNNING:
        return _error(409, "workflow_busy", "This workflow is already processing a step.")
    if run.status == WorkflowRun.Status.WAITING:
        record_audit(
            event_type="workflow.automatic_run",
            actor_id=principal.actor_id,
            roles=principal.roles,
            patient_id=run.patient_id,
            trace_id=str(run.id),
            reason="Review steps are passed without a person; the document says so.",
            metadata={"from_checkpoint": run.checkpoint_json.get("checkpoint", "")},
        )
        try:
            run = run_automatically(run, max_seconds=AUTOMATIC_REQUEST_SECONDS)
        except STEP_ERRORS as exc:
            return _step_error(exc)
    return Response(serialize_workflow(run, viewer_roles=principal.roles))


@api_view(["GET"])
def workflow_activity(request, workflow_id):
    """The plain-language log of every stage, also while the workflow is running."""
    _, run, failure = _own_workflow(request, workflow_id)
    return failure or Response(serialize_activity(run))


@api_view(["GET", "POST"])
def workflow_feedback(request, workflow_id):
    """GET: every inference step with its answer. POST: whether one step's answer was correct."""
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return _authentication_failure(exc)
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        require_patient_access(principal, run.patient_id)
        if principal.actor_id != run.actor_id and "administrator" not in principal.roles:
            raise AuthorizationError("Only the workflow owner or an administrator may review it.")
    except AuthorizationError:
        return Response({"error": {"status": 404, "code": "not_found"}}, status=404)
    if request.method == "GET":
        return Response(
            {
                "workflow_id": str(run.id),
                "approves_training": "administrator" in principal.roles,
                "steps": list_steps(run),
            }
        )
    try:
        payload = InferenceFeedbackRequest.model_validate(request.data)
        correction = require_safe_input(payload.correction, "The correction")
        step, retried, retry_failed = submit_feedback(
            run=run,
            step_id=payload.step_id,
            correct=payload.correct,
            actor_id=principal.actor_id,
            is_admin="administrator" in principal.roles,
            correction=correction,
        )
    except PydanticValidationError as exc:
        # include_input=False: never echo what the client sent.
        detail = exc.errors(include_url=False, include_input=False, include_context=False)
        return _error(400, "invalid_feedback", detail)
    except UnsafeInputError as exc:
        return _error(422, "unsafe_correction", str(exc))
    except InferenceLog.DoesNotExist:
        return _error(404, "step_not_found", "This workflow has no such inference step.")
    except FeedbackNotReadyError as exc:
        return _error(409, "workflow_not_finished", str(exc))
    except FeedbackLockedError as exc:
        return _error(409, "reviewed_by_administrator", str(exc))
    record_audit(
        event_type="workflow.inference_feedback",
        actor_id=principal.actor_id,
        roles=principal.roles,
        patient_id=run.patient_id,
        trace_id=str(run.id),
        metadata={
            "step_id": str(step.id),
            "role": step.role,
            "correct": payload.correct,
            "has_correction": bool(payload.correction.strip()),
        },
    )
    return Response(
        {
            "step": serialize_step(step),
            "retried_step": serialize_step(retried) if retried else None,
            "retry_failed": retry_failed,
        }
    )


@api_view(["POST"])
def workflow_custom_prompt(request, workflow_id):
    """Administrators only: a free-form prompt outside the workflow's roles and output schemas."""
    try:
        principal = authenticate_request(request)
    except AuthenticationError as exc:
        return _authentication_failure(exc)
    try:
        require_role(principal, "administrator")
    except AuthorizationError:
        # Checked before the workflow lookup, so other roles learn nothing about workflow IDs.
        record_audit(
            event_type="workflow.custom_prompt",
            actor_id=principal.actor_id,
            roles=principal.roles,
            outcome="denied",
            reason="Custom prompts require the administrator role.",
            trace_id=str(workflow_id),
        )
        return _error(403, "forbidden", "Custom prompts require the administrator role.")
    run = get_object_or_404(WorkflowRun, pk=workflow_id)
    try:
        payload = CustomPromptRequest.model_validate(request.data)
        result, log = run_custom_prompt(
            run=run,
            prompt=payload.prompt,
            include_context=payload.include_workflow_context,
        )
    except PydanticValidationError as exc:
        detail = exc.errors(include_url=False, include_input=False, include_context=False)
        return _error(400, "invalid_custom_prompt", detail)
    except CustomPromptLimitError as exc:
        return _error(429, "custom_prompt_limit_reached", str(exc))
    except PromptTooLongError as exc:
        return _error(413, "prompt_too_long", str(exc))
    except WorkflowModelError:
        return _error(502, "model_error", "The model could not answer this prompt.")
    record_audit(
        event_type="workflow.custom_prompt",
        actor_id=principal.actor_id,
        roles=principal.roles,
        patient_id=run.patient_id,
        trace_id=str(run.id),
        # The prompt itself stays in the encrypted inference log.
        metadata={
            "prompt_sha256": hashlib.sha256(payload.prompt.encode()).hexdigest(),
            "included_workflow_context": payload.include_workflow_context,
            "step_id": str(log.id) if log else "",
        },
    )
    return Response(
        {
            "step_id": str(log.id) if log else None,
            "answer": result.output["text"],
            "model": result.model,
            "usage": result.usage.model_dump(mode="json"),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
def document_security_inspect(request):
    content = request.data.get("content", "")
    filename = request.data.get("filename", "uploaded-document.txt")
    if not isinstance(content, str) or not content:
        return Response(
            {"error": {"code": "invalid_document", "detail": "content is required"}}, status=400
        )
    scan = scan_untrusted_document(content)
    record_audit(
        event_type="document.prompt_injection_scan",
        actor_id="document-ingest",
        outcome="allowed" if scan.safe else "denied",
        reason="safe" if scan.safe else "document quarantined",
        metadata={
            "filename": filename,
            "matches": list(scan.matches),
            "content_hash": scan.content_hash,
        },
    )
    body = {
        "accepted": scan.safe,
        "quarantined": not scan.safe,
        "risk_level": scan.risk_level,
        "matches": list(scan.matches),
        "content_hash": scan.content_hash,
    }
    return Response(body, status=200 if scan.safe else 422)


@api_view(["POST"])
def generate_view(request):
    """
    POST /api/v1/generate

    Full grounded-generation pipeline:
      retrieve → prompt → model → Pydantic validate → citation check → response

    Request body: GenerationRequest schema
    Response body: GenerationResponse schema

    Error cases (all structured, never 500):
      400 — invalid request fields
      422 — model returned uncorrectable output or bad citations
      503 — retrieval index unavailable
    """
    try:
        gen_request = GenerationRequest.model_validate(request.data)
    except PydanticValidationError as exc:
        return Response(
            {
                "error": {
                    "status": 400,
                    "code": "invalid_request",
                    "detail": exc.errors(include_url=False),
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        result = run_grounded_generation(gen_request)
    except ValueError as exc:
        # Citation grounding failure or unrecoverable parse error
        return Response(
            {
                "error": {
                    "status": 422,
                    "code": "generation_failed",
                    "detail": str(exc),
                }
            },
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    except RuntimeError as exc:
        # Gemini API error
        return Response(
            {
                "error": {
                    "status": 502,
                    "code": "upstream_model_error",
                    "detail": str(exc),
                }
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(result.model_dump(), status=status.HTTP_200_OK)


@api_view(["POST"])
def search_view(request):
    """Plain retrieval endpoint: searches hospital policy knowledge base without an agent."""
    serializer = SearchRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    query = serializer.validated_data["query"]
    top_k = serializer.validated_data.get("top_k", 5)

    engine = get_retrieval_engine()
    results = engine.search(query=query, top_k=top_k)

    results_data = [
        {
            "chunk_id": r.chunk.chunk_id,
            "document_id": r.chunk.document_id,
            "document_title": r.chunk.document_title,
            "section_title": r.chunk.section_title,
            "citation": r.citation,
            "citation_key": r.chunk.citation_key,
            "score": round(r.score, 4),
            "content": r.chunk.content,
        }
        for r in results
    ]

    return Response(
        {
            "query": query,
            "count": len(results_data),
            "results": results_data,
        },
        status=status.HTTP_200_OK,
    )
