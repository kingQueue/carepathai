# Stage 7 tool layer

The public functions in `api.py` are the only supported model-callable tools:

- `get_patient_summary(patient_id)`
- `check_medication_allergies(patient_id)`
- `search_policies(query, top_k=5)`
- `list_required_followups(patient_id)`
- `find_available_appointments(specialty, date_range)`
- `save_draft_plan(patient_id, idempotency_key, plan)`

The model supplies only the Pydantic-validated payload. The application supplies a trusted
`ToolContext` containing the actor ID, roles, and request ID. Never accept roles from model output.

`registry.py` is the allow-list and records each tool's input/result models, roles, timeout,
retry policy, and idempotency behavior. `executor.py` enforces those policies and converts all
expected failures into `ToolCallResult` instead of leaking exceptions.

No tool accepts SQL, table names, filesystem paths, or URLs. Policy search is restricted to the
local BM25 index. `save_draft_plan` only writes a review-required draft and cannot approve it.
Appointment availability is a bounded synthetic local schedule; it never calls an external
scheduling URL and cannot book or modify an appointment.
