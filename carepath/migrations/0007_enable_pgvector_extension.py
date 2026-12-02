from django.db import migrations


def enable_pgvector(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")


class Migration(migrations.Migration):
    dependencies = [("carepath", "0006_observabilityspan_workflowrun_correlation_id_and_more")]
    operations = [migrations.RunPython(enable_pgvector, migrations.RunPython.noop)]
