import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from carepath.costs.evaluation import plan_evaluation_cost


class Command(BaseCommand):
    help = "Show the Stage 13 batch-evaluation estimate and enforce its ceiling."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default="data/evaluations/v1/cases.json")

    def handle(self, *args, **options):
        path = Path(options["dataset"])
        if not path.exists():
            raise CommandError(f"Dataset not found: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        plan = plan_evaluation_cost(
            case_count=len(payload["cases"]),
            batch_size=settings.COST_EVALUATION_BATCH_SIZE,
            ceiling_usd=settings.COST_EVALUATION_SUITE_CEILING_USD,
            input_per_million=settings.COST_FLASH_INPUT_PER_MILLION,
            output_per_million=settings.COST_FLASH_OUTPUT_PER_MILLION,
            batch_discount=settings.COST_BATCH_DISCOUNT,
        )
        self.stdout.write(json.dumps(plan.as_dict(), indent=2))
        if not plan.within_ceiling:
            raise CommandError("Estimated evaluation-suite cost exceeds its configured ceiling.")
