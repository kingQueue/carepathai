import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Patient",
            fields=[
                ("id", models.CharField(max_length=64, primary_key=True, serialize=False)),
                ("given_name", models.CharField(max_length=100)),
                ("family_name", models.CharField(max_length=100)),
                ("birth_date", models.DateField()),
                ("conditions", models.JSONField(default=list)),
                ("allergies", models.JSONField(default=list)),
                ("is_synthetic", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"ordering": ["id"]},
        ),
        migrations.CreateModel(
            name="Appointment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("specialty", models.CharField(max_length=100)),
                ("starts_at", models.DateTimeField(blank=True, null=True)),
                ("status", models.CharField(default="needed", max_length=40)),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="appointments", to="carepath.patient")),
            ],
            options={"ordering": ["starts_at", "specialty"]},
        ),
        migrations.CreateModel(
            name="Medication",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=200)),
                ("dosage", models.CharField(max_length=100)),
                ("status", models.CharField(default="active", max_length=40)),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="medications", to="carepath.patient")),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="DischargePlan",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("request_text", models.TextField()),
                ("summary", models.TextField()),
                ("recommended_actions", models.JSONField(default=list)),
                ("uncertainties", models.JSONField(default=list)),
                ("requires_human_review", models.BooleanField(default=True)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("approved", "Approved")], default="draft", max_length=20)),
                ("approved_by", models.CharField(blank=True, max_length=150)),
                ("approved_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("patient", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="plans", to="carepath.patient")),
            ],
            options={"ordering": ["-created_at"]},
        ),
    ]

