import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0007_enable_pgvector_extension")]

    operations = [
        migrations.CreateModel(
            name="DischargeDocument",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("patient_id", models.CharField(db_index=True, max_length=64)),
                ("ciphertext", models.BinaryField()),
                ("nonce", models.BinaryField(max_length=12)),
                ("payload_sha256", models.CharField(max_length=64)),
                ("key_version", models.CharField(default="local-v1", max_length=40)),
                ("schema_version", models.CharField(default="1.0", max_length=20)),
                ("storage_backend", models.CharField(default="aes256gcm-database", max_length=50)),
                ("omitted_item_count", models.PositiveIntegerField(default=0)),
                ("created_by", models.CharField(max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "workflow",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="discharge_document",
                        to="carepath.workflowrun",
                    ),
                ),
            ],
            options={"ordering": ["-created_at"]},
        )
    ]
