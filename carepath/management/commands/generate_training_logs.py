"""Run different synthetic patients through the workflow with the local Ollama model until the
inference log holds enough entries to review. Run it again to continue after a stop."""

from __future__ import annotations

import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.test.utils import override_settings
from langsmith.utils import get_env_var

from carepath.fhir.synthea import DATA_FILENAME, load_patients
from carepath.mcp.client import MCPClientConnectionError, get_mcp_client
from carepath.tools import ToolContext
from carepath.training.batch import (
    BATCH_ACTOR,
    BATCH_ROLES,
    batch_runs,
    count_entries,
    plan_runs,
    problem,
    run_unattended,
)
from carepath.training.dataset import release_gate_patients
from packages.retrieval.service import get_retrieval_engine

MAX_FAILURES_IN_A_ROW = 3


def check_mcp() -> None:
    context = ToolContext(
        actor_id=BATCH_ACTOR,
        roles=BATCH_ROLES,
        request_id="training-batch-check",
        authorized_patient_ids=frozenset(),
        correlation_id="training-batch-check",
    )
    try:
        get_mcp_client().discover(context)
    except (MCPClientConnectionError, TimeoutError) as exc:
        raise CommandError(
            "The healthcare operations MCP server is not running, so there is no patient data. "
            r"Use .\scripts\start-local-cloud.ps1 -TrainingLogs 100, which starts it."
        ) from exc


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--entries", type=int, default=100, help="Total entries wanted.")
        parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", "gemma4:31b"))
        parser.add_argument("--dry-run", action="store_true", help="Only show the next runs.")

    def handle(self, *args, **options):
        if options["entries"] < 1:
            raise CommandError("--entries must be at least 1.")
        model = options["model"]
        # Always the local model, whatever .env selects: a batch must not spend Gemini budget.
        os.environ["MODEL_PROVIDER"] = "ollama"
        os.environ["OLLAMA_MODEL"] = model
        # A batch would use up the monthly trace quota. LangGraph reads the variable, CarePath
        # the setting below; LangSmith remembers the variable's first value.
        os.environ["LANGSMITH_TRACING"] = "false"
        get_env_var.cache_clear()
        with override_settings(
            LANGSMITH_TRACING=False,
            CLOUD_TRACE_ENABLED=False,
            INFERENCE_SELF_CHECK=False,  # a person reviews these answers
            # Local tokens are free, and some patients have long medication lists.
            COST_WORKFLOW_MAX_TOTAL_TOKENS=150_000,
        ):
            self._run(options["entries"], model, options["dry_run"])

    def _run(self, wanted: int, model: str, dry_run: bool) -> None:
        runs = batch_runs(model)
        entries = count_entries(runs)
        self.stdout.write(f"{entries} of {wanted} entries are ready.")
        plan = plan_runs(
            load_patients(settings.BASE_DIR / "data" / DATA_FILENAME),
            excluded_patients=release_gate_patients(),
            used_requests={run.request_text for run in runs},
        )
        if not dry_run and entries < wanted:
            check_mcp()
            # The first load takes longer than the search tool's timeout, which would leave the
            # first patient without policies.
            self.stdout.write(f"Loaded {len(get_retrieval_engine().chunks)} policy passages.")
        failures = 0
        expected = entries
        while expected < wanted:
            planned = next(plan, None)
            if planned is None:
                raise CommandError(f"No unused patient requests are left. {entries} are ready.")
            if dry_run:
                self.stdout.write(f"{planned.patient_id}  {planned.request}")
                expected += 6  # model steps in one workflow
                continue
            started = time.monotonic()
            try:
                run = run_unattended(planned)
                reason = problem(run)
            except Exception as exc:  # one bad run must not end a long batch
                reason = f"{type(exc).__name__}: {exc}"
            seconds = time.monotonic() - started
            if reason:
                failures += 1
                self.stderr.write(f"Skipped {planned.patient_id} ({seconds:.0f} s): {reason[:500]}")
                if failures == MAX_FAILURES_IN_A_ROW:
                    raise CommandError(
                        f"{failures} runs failed in a row, so the batch stopped. {entries} entries "
                        "are ready; run the command again to continue."
                    )
                continue
            failures = 0
            entries += count_entries([run])
            expected = entries
            self.stdout.write(
                f"{entries}/{wanted}  workflow {run.pk}  patient {planned.patient_id}  "
                f"{seconds:.0f} s"
            )
            self.stdout.flush()
        if not dry_run:
            self.stdout.write(
                f"Done: {entries} entries, all unreviewed. None is training data until an "
                "administrator approves it."
            )
