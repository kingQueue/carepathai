[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [string]$AgentId = "release-gate-analyst",
  [string]$Location = "global",
  # Ask one question after publishing, to check the agent answers.
  [string]$Ask = ""
)

# Creates or updates the Conversational Analytics data agent over carepath_eval.release_gate_results.
# The Terraform google provider has no data-agent resource yet, so this calls the REST API.
# Definition: deploy/data-agents/<AgentId>.json plus <AgentId>.instructions.yaml.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$specPath = Join-Path $root "data-agents\$AgentId.json"
$instructionsPath = Join-Path $root "data-agents\$AgentId.instructions.yaml"

$spec = [System.IO.File]::ReadAllText($specPath) | ConvertFrom-Json
$context = $spec.data_analytics_agent.published_context
foreach ($table in $context.datasource_references.bq.tableReferences) { $table.projectId = $ProjectId }
# ReadAllText returns a plain string; Get-Content adds PSPath/PSDrive notes that ConvertTo-Json walks.
$context.system_instruction = [System.IO.File]::ReadAllText($instructionsPath)

$token = (gcloud auth print-access-token | Out-String).Trim()
if (-not $token) { throw "gcloud auth print-access-token returned nothing; run gcloud auth login." }
$headers = @{ Authorization = "Bearer $token"; "x-goog-user-project" = $ProjectId }
$base = "https://geminidataanalytics.googleapis.com/v1"
$parent = "projects/$ProjectId/locations/$Location"
$name = "$parent/dataAgents/$AgentId"

function Send-Json([string]$Method, [string]$Uri, $Body) {
  $bytes = [System.Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30))
  Invoke-RestMethod -Method $Method -Uri $Uri -Headers $headers -ContentType "application/json; charset=utf-8" -Body $bytes
}

$exists = $true
try { Invoke-RestMethod -Method Get -Uri "$base/$name" -Headers $headers | Out-Null }
catch {
  if ($_.Exception.Response -and [int]$_.Exception.Response.StatusCode -eq 404) { $exists = $false } else { throw }
}

if ($exists) {
  $op = Send-Json "Patch" "$base/${name}?updateMask=description,data_analytics_agent" $spec
  while (-not $op.done) {
    Start-Sleep -Seconds 2
    $op = Invoke-RestMethod -Method Get -Uri "$base/$($op.name)" -Headers $headers
  }
  if ($op.error) { throw "Update failed: $($op.error.message)" }
  Write-Host "Updated data agent $name"
} else {
  Send-Json "Post" "$base/$parent/dataAgents:createSync?data_agent_id=$AgentId" $spec | Out-Null
  Write-Host "Created data agent $name"
}

if ($Ask) {
  $chat = @{
    parent             = $parent
    messages           = @(@{ userMessage = @{ text = $Ask } })
    data_agent_context = @{ data_agent = $name }
  }
  $replies = Send-Json "Post" "$base/${parent}:chat" $chat
  foreach ($reply in $replies) {
    $msg = $reply.systemMessage
    if ($reply.error) { Write-Host "ERROR: $($reply.error.message)" }
    elseif ($msg.text -and $msg.text.textType -eq "FINAL_RESPONSE") { Write-Host ($msg.text.parts -join "") }
    elseif ($msg.data.generatedSql) { Write-Host "SQL: $($msg.data.generatedSql)" }
  }
}
