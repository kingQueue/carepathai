from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from carepath.evaluation.runner import run_dataset


class Command(BaseCommand):
    help = "Run the versioned Stage 11 evaluation dataset and write a JSON report."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dataset", default="data/evaluations/v1/cases.json", help="Versioned dataset path"
        )
        parser.add_argument("--mode", choices=("deterministic", "live"), default="deterministic")
        parser.add_argument(
            "--judge", action="store_true", help="Use local Gemma as an advisory judge"
        )
        parser.add_argument("--manual-review-rate", type=float, default=0.2)
        parser.add_argument("--output", default="reports/evaluations/stage11-latest.json")
        parser.add_argument(
            "--case-id",
            action="append",
            dest="case_ids",
            help="Evaluate only this case ID; repeat to select multiple cases",
        )

    def handle(self, *args, **options):
        rate = options["manual_review_rate"]
        if not 0 <= rate <= 1:
            raise CommandError("--manual-review-rate must be between 0 and 1")
        dataset_path = Path(options["dataset"])
        if not dataset_path.exists():
            raise CommandError(f"Dataset not found: {dataset_path}")
        report = run_dataset(
            dataset_path,
            mode=options["mode"],
            use_judge=options["judge"],
            manual_review_rate=rate,
            case_ids=set(options["case_ids"] or []),
        )
        output_path = Path(options["output"])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
        aggregate = report.aggregate
        self.stdout.write(
            self.style.SUCCESS(
                f"Evaluated {aggregate['case_count']} cases; "
                f"completion={aggregate.get('completion_rate', 0):.3f}; "
                f"retrieval_recall={aggregate.get('retrieval_recall', 0):.3f}; "
                f"report={output_path}"
            )
        )
        if report.manual_review_queue:
            self.stdout.write(
                self.style.WARNING(
                    f"Manual review required for {len(report.manual_review_queue)} judge decisions."
                )
            )
