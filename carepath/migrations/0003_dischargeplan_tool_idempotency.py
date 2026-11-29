from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("carepath", "0002_medication_authored_on_medication_instructions_and_more")]

    operations = [
        migrations.AddField(
            model_name="dischargeplan",
            name="created_by",
            field=models.CharField(blank=True, max_length=150),
        ),
        migrations.AddField(
            model_name="dischargeplan",
            name="idempotency_key",
            field=models.CharField(blank=True, max_length=128, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="dischargeplan",
            name="request_fingerprint",
            field=models.CharField(blank=True, max_length=64),
        ),
    ]
