# Run CarePath locally

[Back to the README](../README.md)

## Set up and run

Follow [Run it yourself](../README.md#run-it-yourself) in the README. In short, you need the MCP
server on port 8001, a model provider (Ollama by default), and Django on port 8000. Both servers must
have the same `MCP_INTERNAL_SECRET`.

- **Settings.** Without a `.env` file, CarePath uses local defaults, including the demo tokens in
  [Roles and access](access-control.md). To change them, copy `.env.example` to `.env`, which Git
  ignores. That example selects Vertex AI (`MODEL_PROVIDER=vertex`); set it to `ollama` to stay local.
- **Patients.** On its own, the MCP server knows one patient, `synthetic-001`. The 50-patient cohort
  below is served from Google Cloud's FHIR store.
- **The token** you paste on the page stays in memory; the browser never writes it to storage.

### Synthea demo cohort

The default seeder reads [data/synthea_fhir_patients.ndjson](../data/synthea_fhir_patients.ndjson).
The file contains one FHIR R4 resource per line for 50 living synthetic patients from Massachusetts.
It combines the Synthea bulk export's patient, condition, allergy, medication, observation, and encounter
files. CarePath imports the records it models. Encounter resources stay in the export for FHIR references.
The old JSON fixture remains available for legacy examples.

The cohort uses Synthea population and clinician seeds of 20261204, a reference date of 2026-12-04,
and one year of export history. Generate it with Java 17 and the
[official Synthea binary](https://github.com/synthetichealth/synthea/wiki/Basic-Setup-and-Running).

```powershell
java '-Dfile.encoding=UTF-8' -Xmx4g -jar synthea-with-dependencies.jar -s 20261204 -cs 20261204 -r 20261204 -p 50 Massachusetts --exporter.years_of_history 1 --exporter.fhir.bulk_data true --exporter.fhir.included_resources Patient,Condition,AllergyIntolerance,MedicationRequest,Observation,Appointment --exporter.hospital.fhir.export false --exporter.practitioner.fhir.export false --generate.only_alive_patients true
```

Combine the resource-type NDJSON files from a fresh export, starting with Patient, and keep each JSON
resource on its own line. The recommended format follows
[Google Cloud's FHIR RESOURCE import guidance](https://docs.cloud.google.com/healthcare-api/docs/how-tos/fhir-import-export).
Use the included cohort to preserve the bundled demo patient ID. The seeder can be rerun without creating
duplicate patients. Its optional --clean flag removes older synthetic patients outside the cohort and
rolls back if a protected record references one.

### Run locally against Google Cloud

For a production-shaped local run, the helper below starts the separate MCP service, verifies it is
healthy, and runs Django locally while all workflow roles use Vertex Gemini and the configured GCP
FHIR and policy sources:

```powershell
gcloud auth application-default login
.\scripts\start-local-cloud.ps1
```

Stopping the script also stops the child MCP process. If Django is started by itself, the workflow
will report `mcp_unavailable` at the care-operations step because patient tools intentionally live in
the separate service.

Answers approved by the administrator in this run go to the same training bucket as the deployed app's
(see [Inference logs, feedback and model training](training.md)).
Plain `manage.py runserver` keeps them on this computer unless you set `INFERENCE_LOG_BUCKET`.

## Quality checks

```powershell
pytest
ruff check .
python manage.py check
```
