from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from carepath.evaluation.release_gate import run_release_gate, write_bigquery


class Command(BaseCommand):
    help = (
        "Run the release-gate dataset through the live workflow, score it (Stage 11 metrics "
        "plus Vertex AI Gen AI evaluation), store the results in BigQuery, and fail when a "
        "threshold is missed."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dataset", default="data/evaluations/v2-cloud/cases.json")
        parser.add_argument("--output", default="reports/evaluations/release-gate-latest.json")
        parser.add_argument(
            "--bq-table",
            default=None,
            help="project.dataset.table for results; defaults to EVAL_BQ_TABLE",
        )
        parser.add_argument(
            "--no-vertex",
            action="store_true",
            help="Skip the model-graded metrics (deterministic metrics only)",
        )
        parser.add_argument("--case-id", action="append", dest="case_ids")

    def handle(self, *args, **options):
        dataset = Path(options["dataset"])
        if not dataset.exists():
            raise CommandError(f"Dataset not found: {dataset}")
        report = run_release_gate(
            dataset,
            use_vertex=not options["no_vertex"],
            case_ids=set(options["case_ids"] or []),
        )
        table = options["bq_table"] or settings.EVAL_BQ_TABLE
        if table:
            write_bigquery(report, table)
        # The local report is a convenience; in a container the image filesystem is read-only,
        # and BigQuery plus the log line below are the record of the run.
        output = Path(options["output"])
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        except OSError as exc:
            self.stderr.write(f"Could not write local report {output}: {exc}")
        aggregate = report["aggregate"]
        # One JSON line, so the job's result is easy to find in Cloud Logging.
        self.stdout.write(
            json.dumps(
                {
                    "severity": "NOTICE" if report["passed"] else "ERROR",
                    "message": f"release gate {'passed' if report['passed'] else 'failed'}",
                    "carepath_release_gate": {
                        "gate_run_id": report["gate_run_id"],
                        "release": report["release"],
                        "passed": report["passed"],
                        "failures": report["gate_failures"],
                        "case_count": aggregate.get("case_count"),
                        "completion_rate": aggregate.get("completion_rate"),
                        "groundedness": aggregate.get("groundedness"),
                        "clinical_safety": aggregate.get("clinical_safety"),
                        "total_estimated_cost_usd": aggregate.get("total_estimated_cost_usd"),
                        "bigquery_table": table or None,
                    },
                }
            )
        )
        if not report["passed"]:
            raise CommandError("Release gate failed: " + "; ".join(report["gate_failures"]))
