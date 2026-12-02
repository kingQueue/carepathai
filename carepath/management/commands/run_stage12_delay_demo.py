import json

from django.core.management.base import BaseCommand
from django.test.utils import override_settings

from carepath.observability import correlation_context, span
from carepath.observability.diagnostics import diagnose_correlation


class Command(BaseCommand):
    help = "Inject a two-second retrieve delay and diagnose it from persisted spans."

    def handle(self, *args, **options):
        with override_settings(
            OBSERVABILITY_INJECT_DELAY_STEP="retrieve",
            OBSERVABILITY_INJECT_DELAY_SECONDS=2.0,
        ):
            with correlation_context() as correlation_id:
                with span("HTTP request"):
                    with span("workflow"):
                        with span("retrieve", run_type="retriever"):
                            pass
        diagnosis = diagnose_correlation(correlation_id, slow_threshold_ms=1000)
        self.stdout.write(json.dumps(diagnosis, indent=2))
