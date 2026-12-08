param(
  [string]$BaseUrl = "http://127.0.0.1:8000",
  [string]$PatientId = "17dbab2b-d080-945a-9f89-f7d1dd916d79",
  # The reviewer's edit at the coordinator checkpoint: pull both follow-up policies so the
  # governance gate sees cardiology-within-7-days against primary-care-within-14-to-30-days.
  [string]$RetrievalQuery = (
    "LACE+ risk stratification low risk primary care follow-up within 14-30 days; " +
    "heart failure high-risk post-discharge window cardiology clinic appointment within " +
    "7 calendar days"
  )
)
# Smoke test for the governed best-practice path, run as an administrator:
#   run 1  conflict -> custom resolution -> best-practice proposal -> confirmed save
#   run 2  the saved best practice is offered again and selected (read-back and, in the cloud,
#          HMAC verification), unless run 1 already found one from an earlier test
# Local only: uses ADMINISTRATOR_DEMO_TOKEN. Behind Identity-Aware Proxy in a project without an
# organization, scripts cannot authenticate; use verify-best-practice-flow.browser.js instead.

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$token = [Environment]::GetEnvironmentVariable("ADMINISTRATOR_DEMO_TOKEN")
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
$requestText = (
  "Prepare a grounded discharge plan for a heart failure patient with a low LACE+ " +
  "readmission score. Decide whether follow-up should be a cardiology appointment within " +
  "7 days or primary care follow-up within 14 to 30 days, check allergies, and verify " +
  "appointments."
)
$customDirection = (
  "For heart failure discharges with a low LACE+ score, schedule cardiology or heart " +
  "failure clinic follow-up within 7 calendar days; the heart-failure pathway takes " +
  "precedence over the generic 14-30 day primary care window. Primary care follow-up may " +
  "be added but does not replace the cardiology visit."
)

function Invoke-SmokeWorkflow {
  $body = @{ patient_id = $PatientId; request = $requestText } | ConvertTo-Json
  $workflow = Invoke-RestMethod -Uri "$BaseUrl/api/v1/workflows" -Method Post `
    -Headers $headers -ContentType "application/json" -Body $body -TimeoutSec 30
  $result = [ordered]@{
    workflow_id = $workflow.id
    checkpoints = [System.Collections.Generic.List[string]]::new()
    resolution = $null
    best_practices_offered = 0
    best_practices_stored = 0
  }

  for ($step = 0; $step -lt 20 -and $workflow.status -eq "waiting"; $step++) {
    $checkpoint = $workflow.checkpoint.checkpoint
    $result.checkpoints.Add($checkpoint)
    $editedValue = $workflow.checkpoint.editable_value
    $confirmWrite = $checkpoint -in @("policy_conflicts", "best_practice_proposal", "discharge_questions")

    if ($checkpoint -eq "coordinator_plan") {
      $plan = $editedValue | ConvertFrom-Json
      $plan.retrieval_query = $RetrievalQuery
      $editedValue = $plan | ConvertTo-Json -Depth 20
    }
    if ($checkpoint -eq "policy_conflicts") {
      $resolutions = foreach ($conflict in $workflow.checkpoint.conflicts) {
        $offered = @($conflict.best_practices | Where-Object { $_ })
        $result.best_practices_offered += $offered.Count
        if ($offered.Count -gt 0) {
          $result.resolution = "best_practice"
          @{ conflict_id = $conflict.conflict_id; selection_type = "best_practice";
             selected_citation = ""; selected_best_practice_id = $offered[0].best_practice_id;
             custom_response = "" }
        } else {
          $result.resolution = "custom"
          @{ conflict_id = $conflict.conflict_id; selection_type = "custom";
             selected_citation = ""; selected_best_practice_id = "";
             custom_response = $customDirection }
        }
      }
      $editedValue = @{ resolutions = @($resolutions) } | ConvertTo-Json -Depth 10
    }
    if ($checkpoint -eq "discharge_questions") {
      $questions = ($editedValue | ConvertFrom-Json).responses
      $responses = @(foreach ($q in $questions) { @{ question_id = $q.question_id; answer = ""; omit = $true } })
      $editedValue = @{ responses = $responses } | ConvertTo-Json -Depth 10
    }

    $resume = @{ action = "continue"; edited_value = $editedValue; confirm_write = $confirmWrite } |
      ConvertTo-Json -Depth 30
    $workflow = Invoke-RestMethod -Uri "$BaseUrl/api/v1/workflows/$($workflow.id)/resume" `
      -Method Post -Headers $headers -ContentType "application/json" -Body $resume -TimeoutSec 180
  }

  if ($workflow.status -ne "completed" -or -not $workflow.document) {
    throw "Workflow $($workflow.id) ended in status '$($workflow.status)' without a document."
  }
  if (-not $result.checkpoints.Contains("policy_conflicts")) {
    throw "Workflow $($workflow.id) did not reach the policy-conflict checkpoint."
  }
  $result.best_practices_stored = @($workflow.state.best_practice_save_results | Where-Object { $_ }).Count
  return [pscustomobject]$result
}

$runs = @(Invoke-SmokeWorkflow)
if ($runs[0].resolution -eq "custom") {
  if ($runs[0].best_practices_stored -lt 1) { throw "The custom resolution did not store a best practice." }
  $runs += Invoke-SmokeWorkflow
  if ($runs[1].resolution -ne "best_practice") {
    throw "The stored best practice was not offered on the next run."
  }
}
$runs | ConvertTo-Json -Depth 10
