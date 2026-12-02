import json

from django.core.management.base import BaseCommand, CommandError

from carepath.observability.diagnostics import diagnose_correlation


class Command(BaseCommand):
    help = "Diagnose slow Stage 12 spans for one correlation ID."

    def add_arguments(self, parser):
        parser.add_argument("correlation_id")
        parser.add_argument("--threshold-ms", type=float, default=1000)

    def handle(self, *args, **options):
        result = diagnose_correlation(
            options["correlation_id"], slow_threshold_ms=options["threshold_ms"]
        )
        if result["diagnosis"] == "no_spans":
            raise CommandError("No spans found for that correlation ID.")
        self.stdout.write(json.dumps(result, indent=2))
