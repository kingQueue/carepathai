from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from carepath.models import InferenceLog
from carepath.observability.inference_log import sync_cloud_copy


class Command(BaseCommand):
    help = "Repeat bucket changes that failed: approved answers missing, or rejected ones left."

    def handle(self, *args, **options):
        if not settings.INFERENCE_LOG_BUCKET:
            raise CommandError("Set INFERENCE_LOG_BUCKET first.")
        pending = InferenceLog.objects.filter(
            Q(human_correct=True, reviewed_by_admin=True, payload_uri="")
            | (Q(human_correct=False) & ~Q(payload_uri=""))
        ).select_related("workflow")
        uploaded = removed = 0
        for log in pending:
            had_copy = bool(log.payload_uri)
            if not sync_cloud_copy(log):
                # The bucket or credentials are the problem, so the rest would fail too.
                raise CommandError(
                    f"Uploaded {uploaded} and removed {removed}, then a change failed. "
                    "Check that the bucket exists and your Google credentials are valid."
                )
            uploaded += bool(log.payload_uri) and not had_copy
            removed += had_copy and not log.payload_uri
        self.stdout.write(f"Uploaded {uploaded} approved answers, removed {removed} rejected ones.")
