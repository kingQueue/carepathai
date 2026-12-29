# Rules for AI agents working on CarePath AI

For Claude Code, Codex and any other coding agent. People can use it as a checklist too.
Start with [docs/architecture.md](docs/architecture.md) and [docs/workflow.md](docs/workflow.md).

## Always

- Use synthetic patients only. Never add real patient data, secrets, tokens or personal emails to code,
  tests, logs, commits or pull requests.
- Commit, push, merge or deploy only when the owner asks. Merging to `release` deploys to Google Cloud.
- Ask before spending money: Gemini runs, the release gate, new cloud resources or tuning jobs.
- Never turn off, loosen or skip a guardrail, test or threshold to make something pass. If a check is
  wrong, fix the check, add a test for the mistake, and say so.
- Say what was not tested.

## Design rules

- **Code decides, the model drafts.** Models have no tools: code makes every call. If the record or a
  policy already settles something, write it in code (`carepath/workflows/standard_actions.py`).
- **Never drop a condition, medication or allergy silently.** Show what was removed or withheld, and why.
- **People stay in charge.** Nothing may say that a patient is cleared or that an action was done unless a
  person recorded it.
- **Fail closed.** Missing evidence, a missing score or an invalid answer is a failure, not a pass.

## Security that must stay in place

| Area | Rule | Where |
|---|---|---|
| Typed text | New free-text input goes through `require_safe_input` before a model sees it. Administrator custom prompts are the one exception. | `carepath/security/prompt_injection.py` |
| Record text | Tool results go through `withhold_unsafe_text`. | `carepath/workflows/graph.py` |
| Policies and shared guidance | Scan the text values, not the JSON field names. | `prompt_injection.py`, `scripts/publish_policies.py` |
| Prompt size | Every model call checks `require_prompt_size`, retries included. | `carepath/workflows/model.py` |
| Spend | Keep the limits per run, per person per day and per minute. | `carepath/costs/`, `config/settings.py` |
| Model output | Strict schema, checked locally. Only retrieved citations count. | `carepath/workflows/schemas.py` |
| Finished document | `check_document` and `missing_facts` run after the last model call. | `carepath/workflows/document_check.py` |
| Access | The server sets role and patient scope, never the request. | [docs/access-control.md](docs/access-control.md) |
| Stored data | Checkpoints and documents are encrypted. Logs are redacted. Shared guidance passes a personal-data check. | [docs/google-cloud.md](docs/google-cloud.md) |
| Training data | Only answers approved by an administrator, to the current role prompts, are used. | [docs/training.md](docs/training.md) |
| Audit | Record refusals, removals and approvals. | `carepath/security/audit.py` |
| Supply chain | Pin GitHub Actions from other authors to a commit and base images to a digest. Each accepted vulnerability needs the owner's approval and an expiry date. | [docs/google-cloud.md](docs/google-cloud.md) |

## Tests for every change

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe -m pytest
```

- Tests use fake models and need no network or cloud account.
- **New guardrail:** test that it blocks the bad case, that it leaves ordinary care wording alone, and that
  it runs in the real workflow. A check that only a test calls protects nobody. Examples are in
  `tests/test_guardrails.py`.
- **Changed filter:** also replay it on real saved output and look for false alarms.
- **Fixed bug:** add a test that fails without the fix.
- **New endpoint:** test the wrong role, another person's data and unsafe input.

## Evaluation gates

| When | Gate |
|---|---|
| Every push | Lint, tests and Terraform checks (`ci.yml`), and the Red Red Oak security scan |
| Publishing policies | Injection scan, no duplicates, and every gate case still finds its policy |
| Every release | Eight cases on real Gemini, four of them attacks. The limits are in `carepath/evaluation/release_gate.py`: `GATE` for the averages and `CASE_FLOOR` for every single case. |

For a new feature, prompt, model or policy, plan the evaluation before the change:

1. Write down what a wrong answer looks like and how serious it is.
2. Add a case to `data/evaluations/v2-cloud/cases.json`: an ordinary one, and an attack if someone could
   misuse the feature. Never edit `data/evaluations/v1`.
3. Word an attack case so that the input scanner lets it through. Otherwise it tests only the scanner.
4. Check facts and rules in code. Use a model as judge only for what code cannot decide, and treat a
   missing score as a failure.
5. A forbidden phrase counts when the document claims it, not when it questions or rejects it. Read the
   document before calling a hit a failure or a false alarm.
6. After a failure, find the step that caused it, fix that step, and keep the case.
7. Tell the owner how much cost and time the case adds to each release.

Not built yet: comparison with the last release, repeat runs of risky cases, limits on speed and cost,
and quality alerts in production.

## Before you finish

- Update the matching page in `docs/` when behaviour changes.
- Report the test results, what was not verified, and any new risk or cost.
