# Feedback and model training

[Back to the README](../README.md)

People review the model's answers, correct them, and the approved ones become its training data.

```text
model call ─> self-check ─> (wrong? answer once more) ─> human checkpoint ─> … ─> document
    │                                                                               │
    ├─> App database: every prompt and answer, encrypted              yes / no for every step
    └─> Cloud Trace: metadata only, no text                                         │
                                                     no: say what was wrong ─> model answers again
                                                                                    │
                    Cloud Storage: de-identified training data  <── administrator says yes
                              │
                              └─> train_from_logs ─> tuned model ─> release gate ─> use it
```

**What reaches the bucket.** Only answers the training run would use: marked **yes** by an
administrator, either as first written or after a correction. Unreviewed answers, answers marked no,
other people's approvals, custom prompts, answers to an older version of a role's prompt and the
release gate's own cases never leave the app. If an administrator changes a yes to a no, the copy is
deleted.

| Place | Content |
|---|---|
| App database, `InferenceLog` | Every prompt, answer and self-check note, AES-256-GCM encrypted. |
| `gs://carepath_training_logs/records/` | One JSON line per approved answer. For BigQuery and training. |
| `gs://carepath_training_logs/messages/` | The same text in the OpenTelemetry GenAI message format that Cloud Trace opens. |
| Cloud Trace | Model, role, tokens, workflow ID and `gen_ai.*_ref` links. No prompt or answer text. |
| Cloud Logging, `carepath-inference` | One reference entry per approved answer, searchable with SQL in Log Analytics. |

Patient IDs, names, birth dates, email addresses and phone numbers are replaced with placeholders
before upload. Upload happens after the workflow has finished, when the patient's name is known, so
every step is cleaned with it. Use synthetic data only all the same. Objects expire after 90 days
(`inference_log_retention_days`), so tune before then or keep the files `train_from_logs` writes.

**Local runs count too.** `scripts/start-local-cloud.ps1` uses the same Gemini model and the same
bucket, so answers approved on your PC and in the cloud train the same model; `source` says which is
which. Load the workflow with the administrator token to approve answers. Plain
`manage.py runserver` keeps everything on this computer unless you set `INFERENCE_LOG_BUCKET`. If an
upload failed, for example offline, run `python manage.py sync_inference_logs`.

**Settings.** `INFERENCE_LOG_BUCKET` (blank = local only) and `INFERENCE_SELF_CHECK`. The cheap
Terraform stack and `scripts/start-local-cloud.ps1` turn both on. Terraform adopts the existing
`carepath_training_logs` bucket on the first apply (see the `import` block in `inference_logs.tf`).

**Self-check.** The model judges each of its answers and answers once more when it finds a concrete
problem. These calls have their own ceilings (`COST_SELF_CHECK_MAX_*`), so they cannot use up the
workflow's budget; when a ceiling is reached or the check fails, the first answer stands. Schema and
citation checks still run in code. The safety review is not self-checked, because it is already an
independent check of the plan: in 60 measured reviews the extra check rejected 16 plans that the
reviewer had approved, mostly over wording, and approved 5 that it had rejected.

**Feedback and corrections.** When a workflow ends, the page lists every step's answer as readable text
and asks whether it was correct. After a no, the reviewer can write what was wrong; the model answers
again from that note, or works out the problem itself when it is left blank, at most twice per step.
The workflow owner can review too, but cannot change an administrator's review. Corrected answers are
only used as training data: the finished document never changes.

**View the logs in Google Cloud**

- **Trace Explorer**: open a `model call` span to see its tokens, or a `human feedback` span to see the
  prompt and answer that were approved.
- **Monitoring > Dashboards > CarePath operations**: yes and no over time, and recently approved answers.
- **BigQuery**: see how much training data each role has, and how much came from corrections:

  ```sql
  SELECT role, COUNT(*) AS examples, COUNTIF(kind = 'feedback_retry') AS corrected
  FROM carepath_eval.inference_logs WHERE human_correct GROUP BY role ORDER BY examples;
  ```

**Generate entries to review**

```powershell
.\scripts\start-local-cloud.ps1 -TrainingLogs 100
```

Runs different synthetic patients through the whole workflow with the local Ollama model
(`OLLAMA_MODEL`) until 100 first answers are in `InferenceLog`. Stop it at any time; the same command
continues. No Gemini model is called. Checkpoints are accepted as shown and open questions are
omitted, so expect mistakes: every answer stays unreviewed, and out of the bucket, until an
administrator approves or corrects it. The release gate's patients and requests are left out.
`python manage.py generate_training_logs --dry-run` lists the next runs.

**Training run**

```powershell
python manage.py train_from_logs                    # dry run: builds the files, bills nothing
python manage.py train_from_logs --submit           # starts a Gemini tuning job on Vertex AI
```

- Learns only from answers an administrator marked **yes**. The model's self-check is never used as a label.
- Leaves out custom prompts, duplicates and the release gate's own cases, so the gate stays fair.
- Leaves out answers whose role prompt has changed since, counted as `outdated prompt` in the
  manifest. Changing a prompt in `carepath/workflows/prompts.py` retires every example approved for
  that role, so settle the prompts before collecting answers.
- Splits training and validation by workflow.
- `--submit` refuses fewer than 100 examples (Google recommends 100 to 500) or an estimated cost above
  `--max-cost-usd` (default $5). Tuning costs $3 per million training tokens, counted once per epoch.
- A tuned model is not used automatically. Set `VERTEX_MODEL` to its endpoint
  (`projects/…/locations/us/endpoints/…`), run the release gate, and keep it only if it passes. Outside
  the global location a tuned model costs 1.5 times the base price per call.

**Retraining trigger.** Every full `release_gate` run gets a quality score: the percentage of cases
whose document has valid citations, no unsafe or unsupported wording, and judge scores at or above
`CASE_FLOOR`. Below `RETRAIN_BELOW_PERCENT` (default 80, so two of the eight cases; 0 = off) the run
takes a snapshot: it builds the dated training files in `reports/training/` from the approved answers.

```powershell
python manage.py release_gate                       # below 80%: snapshot only, no tuning job
python manage.py release_gate --submit-retraining   # below 80%: snapshot and start the billed job
python manage.py release_gate --retrain-below 90    # another threshold for this run
```

- The limits of `train_from_logs` still apply: 100 training examples and $5 per job.
- A missed policy does not lower the score, because tuning cannot fix search. A run with an unfinished
  case or a missing judge score has no score and triggers nothing. Runs with `--case-id` never do.
- The gate still fails as before, and a tuned model is still never used automatically.
- With `--no-vertex` the score has no judge scores, so it finds fewer problems.
- The Cloud Run gate job only logs that the score is low. It has no access to the training bucket and a
  read-only disk, so take the snapshot from your PC with `train_from_logs`.

Relevant code: `carepath/observability/inference_log.py`, `carepath/workflows/self_check.py`,
`carepath/workflows/feedback.py`, `carepath/training/`, `deploy/terraform/cheap/inference_logs.tf`.
