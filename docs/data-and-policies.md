# Patient data and hospital policies

[Back to the README](../README.md)

## Synthetic FHIR Ingestion & Anti-Corruption Layer

External FHIR R4-shaped resources (`Patient`, `Condition`, `MedicationRequest`, `AllergyIntolerance`, `Observation`, `Appointment`) are validated and converted into internal domain objects (`carepath/domain/entities.py`) before database persistence. Raw external schemas are isolated to prevent leakage into business logic and agentic workflows.

### Deliberately Difficult Edge Cases Included:
1. **Medication allergy conflict** (`synthetic-045-allergy-conflict`): Severe documented Penicillin anaphylaxis with an active Amoxicillin prescription.
2. **Missing follow-up appointment** (`synthetic-046-missing-followup`): Acute decompensated heart failure discharge with no active follow-up appointment scheduled.
3. **Conflicting medication entries** (`synthetic-047-med-conflict`): Concurrent duplicate active prescriptions (Lisinopril 10 mg & 20 mg) plus high-dose NSAID with renal impairment.
4. **Incomplete demographic record** (`synthetic-048-incomplete-demographics`): Missing birth date, family name, and contact details.
5. **Recently changed prescription** (`synthetic-049-recent-change`): Discontinued Metformin within 24 hours and newly initiated bedtime insulin glargine.
6. **Duplicate records** (`synthetic-050-duplicate-a` & `synthetic-050-duplicate-b`): Two distinct patient records for the same individual with discordant medication dosages.

### Resilient Validation Challenge:
Submitting malformed FHIR records (e.g. invalid date formats, missing required IDs, or non-array names) returns structured HTTP 400 validation error objects with field-level paths without crashing the service or leaking internal 500 tracebacks.

## Hospital Policy & Clinical Knowledge Base (for RAG)

20 realistic fictional hospital policies and clinical practice guidelines for **Hope Valley Health System (HVHS)** are located in [`data/documents/`](../data/documents). A structured catalog index is maintained in [`data/documents/catalog.json`](../data/documents/catalog.json).

Each document contains institutional metadata (Document ID, Version, Review Date, Policy Citation Key, Target Audience) and operational criteria:
- **Discharge Planning & Readiness** (`POL-DISCH-001`)
- **Fall-Risk Assessment & Mobility Safety** (`POL-FALL-002`)
- **Medication Reconciliation & High-Alert Drugs** (`POL-MEDREC-003`)
- **Diabetes & Glycemic Inpatient-to-Outpatient Guidance** (`CLIN-DIAB-004`)
- **Cardiac & Heart Failure Follow-Up Guidance** (`CLIN-CARD-005`)
- **Transportation Assistance & NEMT Policy** (`POL-TRANS-006`)
- **Limited English Proficiency (LEP) & Interpreter SOP** (`POL-LANG-007`)
- **Anticoagulation Stewardship Protocol** (`POL-ANTICOAG-008`)
- **Renal Medication Safety in CKD** (`POL-NEPH-009`)
- **COPD Discharge Bundle & Inhaler Teaching** (`CLIN-COPD-010`)
- **Acute Ischemic Stroke & TIA Discharge Pathway** (`CLIN-STROKE-011`)
- **Post-Operative Wound Care & SSI Prevention** (`POL-SURG-012`)
- **Complex Wound Care & Pressure Injury Protocol** (`POL-WOUND-013`)
- **Acute Pain Management & Opioid Stewardship** (`POL-PAIN-014`)
- **Durable Medical Equipment (DME) Acquisition** (`POL-DURMED-015`)
- **High-Risk Readmission Outreach Protocol** (`POL-HIGHREADM-016`)
- **Clinical Nutrition & Therapeutic Diets** (`POL-DIET-017`)
- **Behavioral Health & Crisis Safety Planning** (`POL-PSYCH-018`)
- **Advance Directives, POLST & Code Status** (`POL-ADVDIR-019`)
- **Pediatric Discharge Instructions Protocol** (`POL-PEDS-020`)

## Knowledge Base Ingestion & Policy Retrieval

To ingest hospital policies and build the indexed knowledge base for RAG citation search:

1. Put the policies in `data/policies`. This is the local path; larger sets may need batch requests.
2. Build the index:

```powershell
python -m packages.retrieval.ingest --source data/policies
```

This parses markdown documents in `data/policies/` into semantic sections, extracts policy citation keys (e.g. `[HVHS-DISCH-2025.1 §3.2]`), and builds an indexed Okapi BM25 index at `data/index/policy_index.json`.

**Hybrid (semantic) search.** `RETRIEVAL_MODE=hybrid` adds Vertex AI `gemini-embedding-001`
vectors (768 dimensions) to BM25 and merges the two rankings with reciprocal rank fusion
(`packages/retrieval/semantic.py`). BM25 keeps exact terms such as drug names and policy IDs on
top. Embeddings find policies for questions worded differently from the policy text. Vectors live
in memory, with no vector database, and chunks are re-embedded only when their text changes.
Semantic matches below `RETRIEVAL_MIN_SIMILARITY` (0.6) are ignored, so an off-topic question
returns nothing instead of the nearest policy. If Vertex AI is unreachable, search falls back to
BM25 alone. The default is `bm25`, so local runs stay offline; the cloud stack sets `hybrid`
(Terraform `retrieval_mode`). On the synthetic policy set, hybrid kept every release-gate case at
recall 1.0. On 18 everyday paraphrases ("sugars running high and going home on shots"), recall@3
rose from 0.72 to 1.00. Embedding the whole corpus on a cold start takes about 4 seconds and costs
a fraction of a cent.
