import uuid

from django.db import models


class Patient(models.Model):
    id = models.CharField(primary_key=True, max_length=64)
    given_name = models.CharField(max_length=100, blank=True)
    family_name = models.CharField(max_length=100, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=30, blank=True)
    contact_phone = models.CharField(max_length=50, blank=True)
    conditions = models.JSONField(default=list)
    allergies = models.JSONField(default=list)
    is_synthetic = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.id}: {self.given_name} {self.family_name}".strip()


class Medication(models.Model):
    patient = models.ForeignKey(Patient, related_name="medications", on_delete=models.CASCADE)
    name = models.CharField(max_length=200)
    dosage = models.CharField(max_length=100)
    status = models.CharField(max_length=40, default="active")
    authored_on = models.DateField(null=True, blank=True)
    instructions = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]


class Appointment(models.Model):
    patient = models.ForeignKey(Patient, related_name="appointments", on_delete=models.CASCADE)
    specialty = models.CharField(max_length=100)
    starts_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=40, default="needed")

    class Meta:
        ordering = ["starts_at", "specialty"]


class Observation(models.Model):
    patient = models.ForeignKey(Patient, related_name="observations", on_delete=models.CASCADE)
    code = models.CharField(max_length=100)
    display_name = models.CharField(max_length=200)
    value = models.CharField(max_length=100)
    unit = models.CharField(max_length=50, blank=True)
    effective_date = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=40, default="final")

    class Meta:
        ordering = ["-effective_date", "code"]


class DischargePlan(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, related_name="plans", on_delete=models.PROTECT)
    request_text = models.TextField()
    summary = models.TextField()
    recommended_actions = models.JSONField(default=list)
    uncertainties = models.JSONField(default=list)
    requires_human_review = models.BooleanField(default=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    approved_by = models.CharField(max_length=150, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=128, unique=True, null=True, blank=True)
    request_fingerprint = models.CharField(max_length=64, blank=True)
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class WorkflowRun(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting for human review"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        ERROR = "error", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    correlation_id = models.UUIDField(default=uuid.uuid4, db_index=True, editable=False)
    thread_id = models.CharField(max_length=128, unique=True)
    actor_id = models.CharField(max_length=150)
    patient_id = models.CharField(max_length=64)
    request_text = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    state_json = models.JSONField(default=dict)
    checkpoint_json = models.JSONField(default=dict)
    current_role = models.CharField(max_length=80, blank=True)
    current_model = models.CharField(max_length=150, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    context_window = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)
    # At least one review step was passed without a person.
    automatic = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class WorkflowActivity(models.Model):
    """One plain-language log entry of a workflow; see workflows/activity.py."""

    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        DONE = "done", "Done"
        ATTENTION = "attention", "Needs attention"
        FAILED = "failed", "Failed"

    workflow = models.ForeignKey(WorkflowRun, on_delete=models.CASCADE, related_name="activity")
    stage = models.CharField(max_length=64)
    title = models.CharField(max_length=100)
    message = models.TextField(blank=True)
    details = models.JSONField(default=list)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DONE)
    seconds = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]


class DischargeDocument(models.Model):
    """Encrypted final document JSON; plaintext is never stored in a model field."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.OneToOneField(
        WorkflowRun, related_name="discharge_document", on_delete=models.PROTECT
    )
    patient_id = models.CharField(max_length=64, db_index=True)
    ciphertext = models.BinaryField()
    nonce = models.BinaryField(max_length=12)
    payload_sha256 = models.CharField(max_length=64)
    key_version = models.CharField(max_length=40, default="local-v1")
    schema_version = models.CharField(max_length=20, default="1.0")
    storage_backend = models.CharField(max_length=50, default="aes256gcm-database")
    omitted_item_count = models.PositiveIntegerField(default=0)
    created_by = models.CharField(max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class PolicyDecisionFeedback(models.Model):
    """Encrypted human resolution used as an auditable similar-case example."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.ForeignKey(
        WorkflowRun, related_name="policy_decision_feedback", on_delete=models.PROTECT
    )
    conflict_id = models.CharField(max_length=64)
    topic = models.CharField(max_length=100, db_index=True)
    condition_fingerprints = models.JSONField(default=list)
    policy_citations = models.JSONField(default=list)
    ciphertext = models.BinaryField()
    nonce = models.BinaryField(max_length=12)
    payload_sha256 = models.CharField(max_length=64)
    key_version = models.CharField(max_length=40, default="local-v1")
    created_by = models.CharField(max_length=150)
    approved_for_reuse = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "conflict_id"],
                name="unique_workflow_policy_conflict_feedback",
            )
        ]


class InferenceLog(models.Model):
    """One model inference. The prompt and answer are encrypted; see observability/inference_log."""

    class Kind(models.TextChoices):
        WORKFLOW = "workflow", "Workflow step"
        SELF_CHECK_RETRY = "self_check_retry", "Second answer after the model's self-check"
        FEEDBACK_RETRY = "feedback_retry", "Second answer after a person marked it incorrect"
        CUSTOM_PROMPT = "custom_prompt", "Administrator custom prompt"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.ForeignKey(
        WorkflowRun, on_delete=models.CASCADE, related_name="inference_logs"
    )
    # The answer this one replaces.
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="retries"
    )
    sequence = models.PositiveIntegerField()
    role = models.CharField(max_length=64)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.WORKFLOW)
    model = models.CharField(max_length=200)
    system_prompt_sha256 = models.CharField(max_length=64)
    nonce = models.BinaryField()
    ciphertext = models.BinaryField()
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    estimated_cost_usd = models.FloatField(default=0)
    cache_hit = models.BooleanField(default=False)
    # The model's own verdict; the problems it listed are in the encrypted payload.
    self_check_correct = models.BooleanField(null=True, blank=True)
    human_correct = models.BooleanField(null=True, blank=True)
    reviewed_by = models.CharField(max_length=150, blank=True)
    # Only an administrator's approval makes an answer training data.
    reviewed_by_admin = models.BooleanField(default=False)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # Set while the approved copy is in the training bucket.
    payload_uri = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["workflow", "sequence"]


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_type = models.CharField(max_length=100)
    actor_id = models.CharField(max_length=150)
    roles = models.JSONField(default=list)
    patient_id = models.CharField(max_length=64, blank=True)
    outcome = models.CharField(max_length=20)
    reason = models.CharField(max_length=500, blank=True)
    trace_id = models.CharField(max_length=128, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ObservabilitySpan(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        SUCCESS = "success", "Success"
        ERROR = "error", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    correlation_id = models.UUIDField(db_index=True)
    workflow_id = models.UUIDField(null=True, blank=True, db_index=True)
    parent_span_id = models.UUIDField(null=True, blank=True, db_index=True)
    name = models.CharField(max_length=100, db_index=True)
    run_type = models.CharField(max_length=30, default="chain")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RUNNING)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_ms = models.FloatField(default=0)
    metadata = models.JSONField(default=dict, blank=True)
    error_type = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["name", "status"], name="carepath_ob_name_3e3203_idx"),
            models.Index(
                fields=["correlation_id", "started_at"],
                name="carepath_ob_correla_a5bfa8_idx",
            ),
        ]
