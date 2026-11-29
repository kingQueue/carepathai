import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0003_dischargeplan_tool_idempotency")]

    operations = [
        migrations.CreateModel(
            name="WorkflowRun",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("thread_id", models.CharField(max_length=128, unique=True)),
                ("actor_id", models.CharField(max_length=150)),
                ("patient_id", models.CharField(max_length=64)),
                ("request_text", models.TextField()),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("waiting", "Waiting for human review"),
                            ("running", "Running"),
                            ("completed", "Completed"),
                            ("error", "Error"),
                        ],
                        default="running",
                        max_length=20,
                    ),
                ),
                ("state_json", models.JSONField(default=dict)),
                ("checkpoint_json", models.JSONField(default=dict)),
                ("current_role", models.CharField(blank=True, max_length=80)),
                ("current_model", models.CharField(blank=True, max_length=150)),
                ("prompt_tokens", models.PositiveIntegerField(default=0)),
                ("completion_tokens", models.PositiveIntegerField(default=0)),
                ("total_tokens", models.PositiveIntegerField(default=0)),
                ("context_window", models.PositiveIntegerField(default=0)),
                ("error_message", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["-created_at"]},
        )
    ]
