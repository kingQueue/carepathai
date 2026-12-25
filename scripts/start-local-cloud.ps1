param(
  [string]$McpRepoRoot = "F:\healthcare_ops_mcp",
  [string]$ProjectId = "carepathai-516523",
  # Instead of starting the app, run synthetic patients through the workflow with the local
  # Ollama model until this many inference-log entries are ready to review.
  [int]$TrainingLogs = 0
)

$ErrorActionPreference = "Stop"
$appRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\")).Path
$appPython = Join-Path $appRoot ".venv\Scripts\python.exe"
$mcpPython = Join-Path $McpRepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $appPython) -or -not (Test-Path $mcpPython)) {
  throw "Both CarePath and healthcare_ops_mcp virtual environments are required."
}

$neededPorts = if ($TrainingLogs -gt 0) { @(8001) } else { @(8000, 8001) }
$occupiedPorts = $neededPorts | Where-Object {
  Get-NetTCPConnection -State Listen -LocalPort $_ -ErrorAction SilentlyContinue
}
if ($occupiedPorts) {
  throw (
    "Local port(s) $($occupiedPorts -join ', ') are already in use. Stop the old Django/MCP " +
    "processes before starting the production-shaped local stack."
  )
}

gcloud auth application-default print-access-token 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  throw "Application Default Credentials are missing. Run: gcloud auth application-default login"
}

$secretBytes = New-Object byte[] 32
$randomNumberGenerator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$randomNumberGenerator.GetBytes($secretBytes)
$internalSecret = [Convert]::ToBase64String($secretBytes)

$env:MCP_INTERNAL_SECRET = $internalSecret
$env:PATIENT_DATA_BACKEND = "gcp_fhir"
$env:FHIR_STORE_RESOURCE = "projects/$ProjectId/locations/us-central1/datasets/carepath_ai_datastore/fhirStores/carepath_ai"
$env:BEST_PRACTICE_FHIR_STORE_RESOURCE = "projects/$ProjectId/locations/us-central1/datasets/carepath_ai_datastore/fhirStores/best-practices"
$env:FHIR_DATA_CLASSIFICATION = "synthetic"
$env:FHIR_REQUEST_TIMEOUT_SECONDS = "15"
$env:PORT = "8001"

$mcp = Start-Process -FilePath $mcpPython `
  -ArgumentList "-m", "healthcare_ops_mcp.server" `
  -WorkingDirectory $McpRepoRoot `
  -WindowStyle Hidden `
  -PassThru

try {
  $ready = $false
  for ($attempt = 1; $attempt -le 30; $attempt++) {
    try {
      $health = Invoke-RestMethod "http://127.0.0.1:8001/healthz" -TimeoutSec 1
      if ($health.status -eq "ok") {
        $ready = $true
        break
      }
    } catch {
      Start-Sleep -Milliseconds 250
    }
  }
  if (-not $ready) {
    throw "The local MCP server did not become healthy."
  }

  $env:MODEL_PROVIDER = "vertex"
  $env:GCP_PROJECT_ID = $ProjectId
  $env:GCP_REGION = "global"
  $env:VERTEX_MODEL = "gemini-3.1-flash-lite"
  $env:POLICY_SOURCE_BACKEND = "gcs"
  $env:SOURCE_DOCUMENT_BUCKET = "carepath_ai_policy_bucket"
  $env:POLICY_DOCUMENT_PREFIX = "policies/"
  $env:RETRIEVAL_MODE = "hybrid"
  $env:MCP_SERVER_URL = "http://127.0.0.1:8001/mcp"
  $env:MCP_AUTH_MODE = "internal"
  $env:MCP_CLIENT_TIMEOUT_SECONDS = "20"
  # Local runs feed the same training bucket as the cloud app: an answer is uploaded,
  # de-identified, when an administrator approves it. If an upload fails, the answer stays local
  # and "manage.py sync_inference_logs" uploads it later. Metadata-only spans go to Cloud Trace.
  $env:INFERENCE_LOG_BUCKET = "carepath_training_logs"
  $env:INFERENCE_LOG_SOURCE = "local"
  $env:INFERENCE_SELF_CHECK = "true"
  $env:CLOUD_TRACE_ENABLED = "true"
  $env:CLOUD_TRACE_SERVICE_NAME = "carepath-local"
  $env:PORT = "8000"

  & $appPython (Join-Path $appRoot "manage.py") migrate --noinput --verbosity 0
  if ($LASTEXITCODE -ne 0) { throw "The local database could not be updated." }

  if ($TrainingLogs -gt 0) {
    Write-Host "MCP is healthy. Generating training logs with the local model."
    & $appPython (Join-Path $appRoot "manage.py") generate_training_logs --entries $TrainingLogs
    if ($LASTEXITCODE -ne 0) { throw "The training-log batch stopped early. Run it again to continue." }
    return
  }

  Write-Host "MCP is healthy. Warming GCP policies, then starting CarePath with Vertex Gemini."
  & $appPython (Join-Path $appRoot "scripts\run_prewarmed_server.py")
} finally {
  if ($mcp -and -not $mcp.HasExited) {
    Stop-Process -Id $mcp.Id
  }
  $env:MCP_INTERNAL_SECRET = $null
  $internalSecret = $null
  [Array]::Clear($secretBytes, 0, $secretBytes.Length)
  if ($randomNumberGenerator) {
    $randomNumberGenerator.Dispose()
  }
}
