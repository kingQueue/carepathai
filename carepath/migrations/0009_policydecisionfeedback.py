import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0008_dischargedocument")]

    operations = [
        migrations.CreateModel(
            name="PolicyDecisionFeedback",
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
                ("conflict_id", models.CharField(max_length=64)),
                ("topic", models.CharField(db_index=True, max_length=100)),
                ("condition_fingerprints", models.JSONField(default=list)),
                ("policy_citations", models.JSONField(default=list)),
                ("ciphertext", models.BinaryField()),
                ("nonce", models.BinaryField(max_length=12)),
                ("payload_sha256", models.CharField(max_length=64)),
                ("key_version", models.CharField(default="local-v1", max_length=40)),
                ("created_by", models.CharField(max_length=150)),
                ("approved_for_reuse", models.BooleanField(db_index=True, default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "workflow",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="policy_decision_feedback",
                        to="carepath.workflowrun",
                    ),
                ),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="policydecisionfeedback",
            constraint=models.UniqueConstraint(
                fields=("workflow", "conflict_id"),
                name="unique_workflow_policy_conflict_feedback",
            ),
        ),
    ]
