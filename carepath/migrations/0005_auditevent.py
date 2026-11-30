import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0004_workflowrun")]
    operations = [
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("event_type", models.CharField(max_length=100)),
                ("actor_id", models.CharField(max_length=150)),
                ("roles", models.JSONField(default=list)),
                ("patient_id", models.CharField(blank=True, max_length=64)),
                ("outcome", models.CharField(max_length=20)),
                ("reason", models.CharField(blank=True, max_length=500)),
                ("trace_id", models.CharField(blank=True, max_length=128)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["-created_at"]},
        )
    ]
