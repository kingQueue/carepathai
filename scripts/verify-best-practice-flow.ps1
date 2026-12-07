param(
  [string]$BaseUrl = "http://127.0.0.1:8000",
  [string]$PatientId = "17dbab2b-d080-945a-9f89-f7d1dd916d79",
  # Cloud: the service is behind Identity-Aware Proxy. Use your gcloud identity token; your
  # account must be enrolled (iap_principals) with the administrator role.
  [switch]$UseIap
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ($UseIap) {
  $token = (gcloud auth print-identity-token).Trim()
  if (-not $token) { throw "gcloud auth print-identity-token returned no token. Run gcloud auth login." }
} else {
  $token = [Environment]::GetEnvironmentVariable("ADMINISTRATOR_DEMO_TOKEN")
}
if ([string]::IsNullOrWhiteSpace($token)) {
  $tokenLine = Get-Content (Join-Path $repoRoot ".env") |
    Where-Object { $_ -match '^ADMINISTRATOR_DEMO_TOKEN=' } |
    Select-Object -First 1
  if (-not $tokenLine) {
    throw "ADMINISTRATOR_DEMO_TOKEN is not configured in the process environment or ignored local .env file."
  }
  $token = $tokenLine.Substring($tokenLine.IndexOf('=') + 1).Trim()
}
$headers = @{ Authorization = "Bearer $token" }
$request = @{
  patient_id = $PatientId
  request = (
    "Prepare a grounded discharge plan. Compare CLIN-CARD-005 cardiology follow-up " +
    "within 7 days with POL-HIGHREADM-016 low-risk primary-care follow-up within " +
    "14 to 30 days. Flag the conflict for human resolution, check allergies, and " +
    "verify appointments."
  )
} | ConvertTo-Json

$workflow = Invoke-RestMethod -Uri "$BaseUrl/api/v1/workflows" -Method Post `
  -Headers $headers -ContentType "application/json" -Body $request -TimeoutSec 30
$seen = [System.Collections.Generic.List[string]]::new()

for ($step = 0; $step -lt 20 -and $workflow.status -ne "completed"; $step++) {
  $checkpoint = $workflow.checkpoint.checkpoint
  $seen.Add($checkpoint)
  $editedValue = $workflow.checkpoint.editable_value
  $confirmWrite = $checkpoint -in @(
    "policy_conflicts",
    "best_practice_proposal",
    "discharge_questions"
  )

  if ($checkpoint -eq "discharge_questions") {
    $responses = @(
      foreach ($question in $workflow.checkpoint.questions) {
        @{
          question_id = $question.question_id
          answer = ""
          omit = $true
        }
      }
    )
    $editedValue = @{ responses = $responses } | ConvertTo-Json -Depth 10
  }

  $body = @{
    action = "continue"
    edited_value = $editedValue
    confirm_write = $confirmWrite
  } | ConvertTo-Json -Depth 30
  $workflow = Invoke-RestMethod `
    -Uri "$BaseUrl/api/v1/workflows/$($workflow.id)/resume" `
    -Method Post -Headers $headers -ContentType "application/json" `
    -Body $body -TimeoutSec 180
}

if ($workflow.status -ne "completed" -or -not $workflow.document) {
  throw "Workflow $($workflow.id) ended in status '$($workflow.status)' without a document."
}
if (-not $seen.Contains("policy_conflicts")) {
  throw "The smoke workflow did not exercise the policy-conflict checkpoint."
}
[pscustomobject]@{
  workflow_id = $workflow.id
  status = $workflow.status
  checkpoints = $seen
  best_practices_stored = @($workflow.state.best_practice_save_results).Count
  best_practice_proposal_reviewed = $seen.Contains("best_practice_proposal")
  document_ready = [bool]$workflow.document
} | ConvertTo-Json -Depth 10

$token = $null
