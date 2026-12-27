# CarePath AI

**AI agents that draft hospital discharge plans, with a clinician approving every step.**

[![CI](https://github.com/kingQueue/carepathai/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kingQueue/carepathai/actions/workflows/ci.yml)
[![Release](https://github.com/kingQueue/carepathai/actions/workflows/release.yml/badge.svg?branch=release)](https://github.com/kingQueue/carepathai/actions/workflows/release.yml)

[Watch the demo](https://kingqueue.github.io/carepath_website/#demo) ·
[Read a sample run](https://kingqueue.github.io/carepath_website/walkthrough.html) ·
[Website](https://kingqueue.github.io/carepath_website/) ·
[Test results](https://kingqueue.github.io/carepath_website/improvements.html)

Patients often wait for discharge because someone has to gather their record, medications, follow-up
visits and hospital policy into one document. CarePath AI drafts that document. It cites the policy
behind its instructions, flags what is missing, and leaves the decisions to a person.

It is a portfolio project that runs on Google Cloud. **It uses synthetic data only and is not for
clinical care.**

<img src="docs/images/workflow-log.png" width="640" alt="The log of an automatic CarePath run. It lists each step, from reviewing the patient to writing the discharge document, with its result and how long it took.">

*The log of an automatic run. The [sample run](https://kingqueue.github.io/carepath_website/walkthrough.html)
explains it step by step.*

## How it works

| Step | What happens |
|---|---|
| 1. Coordinator | Outlines the work and what to search for |
| 2. Evidence researcher | Finds the hospital policies that apply, with citations |
| 3. Care operations | Reads the patient record through a private tool server, checks medications, allergies and visits, and writes the plan |
| 4. Evidence check | Code, not AI, confirms that no evidence is missing and looks for conflicting policies |
| 5. Safety reviewer | Looks for gaps and can send the plan back once |
| 6. Open questions | The clinician answers whatever the record doesn't say |
| 7. Document writer | Drafts the document, which is encrypted and available as a PDF |

The workflow pauses for a person to edit or approve the work. It can also run automatically; the
document then says that nobody has reviewed it.

```mermaid
flowchart LR
  U[Clinician] --> IAP[Google sign-in<br/>Identity-Aware Proxy]
  IAP --> APP[CarePath app<br/>Django + LangGraph<br/>Cloud Run]
  APP --> G[Gemini on Vertex AI]
  APP --> P[(Hospital policies<br/>Cloud Storage)]
  APP -->|signed request| MCP[MCP tool server<br/>private Cloud Run]
  MCP --> F[(Patient records<br/>FHIR store)]
  APP --> D[Encrypted document<br/>and PDF]
```

The [MCP tool server](https://github.com/kingQueue/healthcare_ops_mcp) has its own repository.

## Results

Every test patient is synthetic, and a plan passes only if it clears every automatic check.

| Measure | First round | Latest round |
|---|---|---|
| Test patients passing | 0 of 22 | **19 of 22** |
| New requests passing, for patients already tested | Not measured | **11 of 11** |
| Typical time per plan | 112 seconds | 65 seconds |

At Google's list price, a plan costs about 2 cents in AI calls.

- The fixes were made using these 22 patients, so results on new patients may be lower.
- No clinician has validated the checks.
- Two of the three misses were fixed and passed when rerun. The third was a false alarm in the checks.
  The full test hasn't been repeated since.

[What failed and how it was fixed](https://kingqueue.github.io/carepath_website/improvements.html)

## Engineering highlights

- **Rules in code, judgement in the model.** Code writes what policy always requires and lists every
  active medication, so the model can't forget them.
- **Hybrid policy search.** Keyword and semantic search together found the right policy in the top three
  for all 18 everyday-language test questions, up from 72% with keywords alone.
- **Security.** Google sign-in, a tool server that can't be reached from the internet, encrypted workflow
  state, checks for prompt injection, and audit logs kept for a year.
- **Automated releases.** Merging to `release` tests, scans, versions and deploys the app. Gemini must
  pass a scored evaluation before the live app changes. No cloud key is stored in GitHub.
- **Monitoring.** Traces, dashboards, reliability targets and alerts, including one for cost.
- **Learning from corrections.** Only answers that an administrator approved can become training data.

**Built with** Python, Django, LangGraph, Gemini on Vertex AI, Model Context Protocol, FHIR R4, Cloud Run,
Terraform and GitHub Actions.

## Run it yourself

You need Python 3.14, [Ollama](https://ollama.com), and a computer that can run a 31-billion-parameter
model. The commands are for Windows PowerShell.

**1. Start the tool server** in one terminal:

```powershell
git clone https://github.com/kingQueue/healthcare_ops_mcp
cd healthcare_ops_mcp
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:MCP_INTERNAL_SECRET = "local-demo-secret-123"
$env:PORT = "8001"
python -m healthcare_ops_mcp.server
```

**2. Start CarePath** in a second terminal:

```powershell
ollama pull gemma4:31b
git clone https://github.com/kingQueue/carepathai
cd carepathai
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
$env:MCP_INTERNAL_SECRET = "local-demo-secret-123"
python manage.py migrate
python manage.py seed_synthetic
python manage.py runserver
```

**3. Open** http://127.0.0.1:8000/workflow. Enter the token `test-only-administrator-token` and the patient
`synthetic-001`, then start the workflow. A local model takes several minutes per plan.

To use Gemini instead of Ollama, set `MODEL_PROVIDER` to `gemini` and add a `GEMINI_API_KEY`. See
[Run CarePath locally](docs/local-setup.md) for the other settings.

**Run the checks:** `pytest`, `ruff check .` and `python manage.py check`.

## What it would need for real patients

- A database that survives restarts. The low-cost deployment uses temporary storage; the full Terraform
  setup includes PostgreSQL.
- A business associate agreement (BAA) with Google.
- Clinical validation, and an independent security review.
- Integration with a hospital's record system.

## Documentation

| Page | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Services, API routes, the tool server and cloud data |
| [Workflow](docs/workflow.md) | Agents, review steps, safety checks and cost controls |
| [Patient data and policies](docs/data-and-policies.md) | FHIR validation, the policy library and search |
| [Roles and access](docs/access-control.md) | Who can do what, and custom prompts |
| [Google Cloud](docs/google-cloud.md) | Deployment, security controls, monitoring and the release gate |
| [CI and releases](docs/releasing.md) | How a merge becomes a deployed version |
| [Feedback and training](docs/training.md) | Reviewing answers and tuning the model |
| [Run locally](docs/local-setup.md) | Settings, the patient cohort and local runs against Google Cloud |
| [Security test](docs/owasp-red-team-final.md) | The attacks tried and the controls that stop them |

Notes from earlier stages of the build, which may not match the current version:
[security](docs/stage10-security.md), [evaluation](docs/stage11-evaluation.md),
[observability](docs/stage12-observability.md), [cost](docs/stage13-cost-engineering.md) and
[Google Cloud](docs/stage14-google-cloud.md).
