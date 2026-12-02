import uuid

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0005_auditevent")]
    operations = [
        migrations.AddField(
            model_name="workflowrun",
            name="correlation_id",
            field=models.UUIDField(db_index=True, default=uuid.uuid4, editable=False),
        ),
        migrations.CreateModel(
            name="ObservabilitySpan",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("correlation_id", models.UUIDField(db_index=True)),
                ("workflow_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("parent_span_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("name", models.CharField(db_index=True, max_length=100)),
                ("run_type", models.CharField(default="chain", max_length=30)),
                ("status", models.CharField(choices=[("running", "Running"), ("success", "Success"), ("error", "Error")], default="running", max_length=20)),
                ("started_at", models.DateTimeField()),
                ("ended_at", models.DateTimeField(blank=True, null=True)),
                ("duration_ms", models.FloatField(default=0)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("error_type", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "ordering": ["-started_at"],
                "indexes": [
                    models.Index(fields=["name", "status"], name="carepath_ob_name_3e3203_idx"),
                    models.Index(fields=["correlation_id", "started_at"], name="carepath_ob_correla_a5bfa8_idx"),
                ],
            },
        ),
    ]
