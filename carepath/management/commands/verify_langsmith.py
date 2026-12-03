import json
import time

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from langsmith.utils import LangSmithNotFoundError

from carepath.observability import correlation_context, span
from carepath.observability.tracing import get_langsmith_client


class Command(BaseCommand):
    help = "Send a nested smoke trace to LangSmith and verify it can be read back."

    def handle(self, *args, **options):
        if not settings.LANGSMITH_TRACING or not settings.LANGSMITH_API_KEY:
            raise CommandError(
                "LangSmith export is disabled. Set LANGSMITH_TRACING=true and "
                "LANGSMITH_API_KEY in .env, then rerun this command."
            )
        with correlation_context() as correlation_id:
            with span("HTTP request", metadata={"smoke_test": True}) as root:
                with span("workflow", metadata={"smoke_test": True}):
                    with span("retrieve", run_type="retriever", metadata={"smoke_test": True}):
                        pass
        client = get_langsmith_client()
        if client is None:
            raise CommandError("LangSmith client initialization failed.")
        client.flush()
        remote = None
        for attempt in range(10):
            try:
                remote = client.read_run(root.span_id, load_child_runs=True)
                break
            except LangSmithNotFoundError as exc:
                if attempt == 9:
                    raise CommandError(
                        "LangSmith trace ingestion did not complete within 10 seconds."
                    ) from exc
                time.sleep(1)
        if remote is None:
            raise CommandError("LangSmith trace read-back returned no run.")
        result = {
            "verified": str(remote.id) == str(root.span_id),
            "project": settings.LANGSMITH_PROJECT,
            "run_id": str(root.span_id),
            "correlation_id": str(correlation_id),
            "child_spans": [item.name for item in remote.child_runs or []],
            "langsmith_url": "https://smith.langchain.com/",
        }
        if not result["verified"]:
            raise CommandError("LangSmith accepted the trace but read-back verification failed.")
        self.stdout.write(json.dumps(result, indent=2))
