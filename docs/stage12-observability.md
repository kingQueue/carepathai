# Stage 12 — observability

Every request receives a UUID correlation ID in `X-Correlation-ID`. Workflow creation persists
that ID, workflow detail/resume requests recover it from the URL when the caller omits the header,
and MCP metadata carries it across the tool boundary. The workflow API and browser display it.

Spans are always written to the local `ObservabilitySpan` table. When LangSmith is configured,
the same span UUIDs and parent relationships are exported to the `carepath-stage12` project.
Inputs contain identifiers and redacted metrics rather than patient summaries.

## Enable LangSmith

Add these values to the uncommitted local `.env` file:

```dotenv
LANGSMITH_TRACING=true
LANGSMITH_API_KEY=<your LangSmith API key>
LANGSMITH_PROJECT=carepath-stage12
LANGSMITH_ENDPOINT=https://api.smith.langchain.com
```

Restart Django, then send and read back a nested smoke trace:

```powershell
python manage.py verify_langsmith
```

Open <https://smith.langchain.com/>, select **Tracing Projects**, then open
`carepath-stage12`. Filter metadata with the correlation ID displayed by the workflow or local
dashboard. Each workflow segment appears below `HTTP request` and `workflow`, with named spans for
`retrieve`, `model call`, `medication tool`, `scheduling tool`, `safety review`, and `persistence`.

The API key is intentionally never committed. The dashboard reports whether remote export is
enabled and continues to work locally when LangSmith is offline.

## Dashboard

Open <http://127.0.0.1:8000/observability>. It reports:

- successful completed workflows;
- failure rate for each named step;
- P50 and P95 step latency;
- average tokens per correlated workflow;
- estimated cost divided by successful workflows;
- retrieval-engine cache hit rate;
- medication and scheduling tool retries;
- average BM25 quality grouped by document ID and policy version;
- recent correlation traces with inspectable span metadata.

The backing JSON endpoint is `GET /api/v1/observability/summary`. Add
`?correlation_id=<uuid>` to inspect one trace.

## Two-second-delay challenge

Run the deterministic demonstration:

```powershell
python manage.py run_stage12_delay_demo
```

It injects exactly two seconds into `retrieve`, records the normal nested trace, then queries the
span store. The diagnostic identifies the deepest slow leaf (`retrieve`) even though its parent
`workflow` and `HTTP request` spans are also slow. No diagnostic decision uses print statements.

Diagnose any existing trace with:

```powershell
python manage.py diagnose_stage12 <correlation-id> --threshold-ms 1000
```

To inject the same delay into a real workflow, set the following temporarily, restart Django,
run a workflow, and then remove the setting:

```dotenv
OBSERVABILITY_INJECT_DELAY_STEP=retrieve
OBSERVABILITY_INJECT_DELAY_SECONDS=2
```
