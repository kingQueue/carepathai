from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from carepath.models import InferenceLog
from carepath.observability.inference_log import is_sampled, upload


class Command(BaseCommand):
    help = "Upload inference logs that never reached INFERENCE_LOG_BUCKET (for example, offline)."

    def handle(self, *args, **options):
        if not settings.INFERENCE_LOG_BUCKET:
            raise CommandError("Set INFERENCE_LOG_BUCKET first.")
        pending = [
            log
            for log in InferenceLog.objects.filter(payload_uri="").select_related("workflow")
            if log.human_correct is not None or is_sampled(log.workflow_id)
        ]
        uploaded = 0
        for log in pending:
            if not upload(log):
                # The bucket or credentials are the problem, so the rest would fail too.
                raise CommandError(
                    f"Uploaded {uploaded} of {len(pending)}, then an upload failed. "
                    "Check that the bucket exists and your Google credentials are valid."
                )
            uploaded += 1
        self.stdout.write(f"Uploaded {uploaded} inference logs.")
