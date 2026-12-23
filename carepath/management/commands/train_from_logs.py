"""Build a supervised-tuning set from reviewed inference logs and, with --submit, tune Gemini.

Without --submit nothing leaves this computer and nothing is billed."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from carepath.training.dataset import RECOMMENDED_EXAMPLES, build_training_set, to_jsonl

ADAPTER_SIZES = {1: "ONE", 2: "TWO", 4: "FOUR", 8: "EIGHT", 16: "SIXTEEN"}


def bucket_records(bucket_name: str) -> list[dict]:
    from google.cloud import storage

    client = storage.Client(project=settings.GCP_PROJECT_ID or None)
    return [
        json.loads(blob.download_as_text(encoding="utf-8"))
        for blob in client.list_blobs(bucket_name, prefix="records/")
    ]


def local_records() -> list[dict]:
    from carepath.models import InferenceLog
    from carepath.observability.inference_log import build_record

    reviewed = InferenceLog.objects.exclude(human_correct=None).select_related("workflow")
    return [build_record(log) for log in reviewed]


def release_gate_requests() -> set[str]:
    folder = Path(settings.BASE_DIR) / "data" / "evaluations"
    return {
        case["request"]
        for path in folder.rglob("cases.json")
        for case in json.loads(path.read_text(encoding="utf-8")).get("cases", [])
        if case.get("request")
    }


def tuning_request(*, train_uri, validation_uri, epochs, adapter_size, name) -> dict:
    spec = {
        "trainingDatasetUri": train_uri,
        "hyperParameters": {
            "epochCount": epochs,
            "adapterSize": f"ADAPTER_SIZE_{ADAPTER_SIZES[adapter_size]}",
        },
        # One endpoint, not one per checkpoint.
        "exportLastCheckpointOnly": True,
    }
    if validation_uri:
        spec["validationDatasetUri"] = validation_uri
    return {
        "baseModel": settings.COST_FLASH_LITE_MODEL,
        "supervisedTuningSpec": spec,
        "tunedModelDisplayName": name,
    }


def submit_tuning_job(body: dict, location: str) -> dict:
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, _project = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    # Gemini 3 and later tune only on the us and eu multi-region endpoints.
    response = AuthorizedSession(credentials).post(
        f"https://aiplatform.{location}.rep.googleapis.com/v1/projects/"
        f"{settings.GCP_PROJECT_ID}/locations/{location}/tuningJobs",
        json=body,
        timeout=60,
    )
    if response.status_code >= 400:
        raise CommandError(f"Vertex AI refused the tuning job: HTTP {response.status_code}")
    return response.json()


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--source", choices=["bucket", "local"], default="bucket")
        parser.add_argument("--output", default="reports/training")
        parser.add_argument("--epochs", type=int, default=3)
        parser.add_argument("--adapter-size", type=int, choices=sorted(ADAPTER_SIZES), default=4)
        parser.add_argument("--validation-fraction", type=float, default=0.1)
        parser.add_argument("--min-examples", type=int, default=RECOMMENDED_EXAMPLES)
        parser.add_argument("--max-cost-usd", type=float, default=5.0)
        parser.add_argument("--location", choices=["us", "eu"], default="us")
        parser.add_argument(
            "--submit", action="store_true", help="Upload the files and start a billed tuning job."
        )

    def handle(self, *args, **options):
        bucket = settings.INFERENCE_LOG_BUCKET
        if (options["source"] == "bucket" or options["submit"]) and not bucket:
            raise CommandError("Set INFERENCE_LOG_BUCKET, or use --source local without --submit.")
        if options["epochs"] < 1 or not 0 <= options["validation_fraction"] < 1:
            raise CommandError("--epochs must be at least 1 and --validation-fraction below 1.")
        records = local_records() if options["source"] == "local" else bucket_records(bucket)
        dataset = build_training_set(
            records,
            held_out_requests=release_gate_requests(),
            validation_fraction=options["validation_fraction"],
        )
        name = f"carepath-{datetime.now(UTC):%Y%m%d-%H%M%S}"
        folder = Path(options["output"]) / name
        folder.mkdir(parents=True)
        files = {"train.jsonl": to_jsonl(dataset.train)}
        if dataset.validation:
            files["validation.jsonl"] = to_jsonl(dataset.validation)
        cost = dataset.estimated_cost_usd(options["epochs"])
        manifest = {
            "name": name,
            "records_read": len(records),
            "train_examples": len(dataset.train),
            "validation_examples": len(dataset.validation),
            "examples_by_role": dict(dataset.roles),
            "skipped": dict(dataset.skipped),
            "epochs": options["epochs"],
            "estimated_training_tokens": dataset.training_tokens(options["epochs"]),
            "estimated_cost_usd": round(cost, 4),
        }
        files["manifest.json"] = json.dumps(manifest, indent=2) + "\n"
        for filename, body in files.items():
            (folder / filename).write_text(body, encoding="utf-8", newline="\n")
        self.stdout.write(files["manifest.json"])
        self.stdout.write(f"Files written to {folder}")
        if not options["submit"]:
            self.stdout.write("Dry run: nothing was uploaded and no tuning job was started.")
            return
        if len(dataset.train) < options["min_examples"]:
            raise CommandError(
                f"{len(dataset.train)} training examples; at least {options['min_examples']} are "
                "needed. Review more workflow steps first."
            )
        if cost > options["max_cost_usd"]:
            raise CommandError(
                f"Estimated cost ${cost:.2f} is above --max-cost-usd {options['max_cost_usd']:.2f}."
            )
        self._submit(bucket, name, files, options)

    def _submit(self, bucket, name, files, options):
        from google.cloud import storage

        target = storage.Client(project=settings.GCP_PROJECT_ID or None).bucket(bucket)
        for filename, body in files.items():
            target.blob(f"training/{name}/{filename}").upload_from_string(
                body, content_type="application/json", timeout=60
            )
        base = f"gs://{bucket}/training/{name}"
        job = submit_tuning_job(
            tuning_request(
                train_uri=f"{base}/train.jsonl",
                validation_uri=f"{base}/validation.jsonl" if "validation.jsonl" in files else "",
                epochs=options["epochs"],
                adapter_size=options["adapter_size"],
                name=name,
            ),
            options["location"],
        )
        self.stdout.write(f"Started {job.get('name', 'the tuning job')}.")
        self.stdout.write(
            "When it finishes, set VERTEX_MODEL to its endpoint and run the release gate before "
            "using it."
        )
