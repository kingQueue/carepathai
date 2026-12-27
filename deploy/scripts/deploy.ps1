param(
  [Parameter(Mandatory = $true)][ValidateSet("cheap", "full")][string]$Pass,
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [Parameter(Mandatory = $true)][string]$BillingAccount,
  [string]$Region = "us-central1",
  [string]$BudgetEmail = "",
  [switch]$EnableDatabase,
  [string]$McpRepoRoot = "",
  # Skip Terraform's budget when one already exists (for example, created in the console).
  [switch]$SkipBudget,
  # Rebuild and recheck images even when the commit already passed the security gate.
  [switch]$Rescan
)

$ErrorActionPreference = "Stop"
# The Cloud SDK's gcloud.ps1 wrapper, which PowerShell prefers over gcloud.cmd, turns gcloud's
# ordinary stderr messages ("Updated property ...") into terminating errors under Stop. Call the
# native gcloud.cmd instead; steps still fail on gcloud's exit code through Assert-Exit.
$gcloudNative = Get-Command gcloud.cmd -CommandType Application -ErrorAction SilentlyContinue |
  Select-Object -First 1
if ($gcloudNative) {
  function gcloud {
    $ErrorActionPreference = "Continue"
    & $gcloudNative.Source @args
  }
}
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $McpRepoRoot) {
  $McpRepoRoot = Join-Path (Split-Path $repoRoot -Parent) "healthcare_ops_mcp"
}
if (-not (Test-Path (Join-Path $McpRepoRoot "Dockerfile"))) {
  throw "Standalone MCP repository not found at $McpRepoRoot. Pass -McpRepoRoot explicitly."
}
$bootstrap = Join-Path $repoRoot "deploy\terraform\bootstrap"
$stack = Join-Path $repoRoot "deploy\terraform\$Pass"

foreach ($command in @("gcloud", "terraform")) {
  if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
    throw "$command is required. Install it before running this script."
  }
}

if (-not (gcloud auth application-default print-access-token 2>$null)) {
  throw "Application Default Credentials are missing. Run: gcloud auth application-default login"
}

gcloud projects describe $ProjectId --format="value(projectId)" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  gcloud projects create $ProjectId --name="CarePath AI"
}
$billingId = $BillingAccount -replace "^billingAccounts/", ""
gcloud billing projects link $ProjectId --billing-account=$billingId | Out-Null
# $ErrorActionPreference does not stop on a failed native command in Windows PowerShell 5.1.
function Assert-Exit([string]$Step) {
  if ($LASTEXITCODE -ne 0) { throw "$Step failed with exit code $LASTEXITCODE." }
}

gcloud config set project $ProjectId | Out-Null
gcloud services enable serviceusage.googleapis.com cloudresourcemanager.googleapis.com `
  --project=$ProjectId | Out-Null
Assert-Exit "Enabling base APIs"

# Bootstrap the state bucket once: apply with local state, then move that state into the bucket.
$stateBucket = "$ProjectId-carepath-tfstate"
gcloud storage buckets describe "gs://$stateBucket" --project=$ProjectId 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  $override = Join-Path $bootstrap "backend_override.tf"
  Set-Content -Path $override -Encoding ascii -Value "terraform {`n  backend `"local`" {}`n}"
  try {
    terraform "-chdir=$bootstrap" init -input=false -reconfigure; Assert-Exit "Bootstrap init"
    terraform "-chdir=$bootstrap" apply -input=false -auto-approve `
      "-var=project_id=$ProjectId" "-var=region=$Region"
    Assert-Exit "Bootstrap apply"
  } finally {
    Remove-Item $override -ErrorAction SilentlyContinue
  }
  terraform "-chdir=$bootstrap" init -input=false -migrate-state -force-copy `
    "-backend-config=bucket=$stateBucket" `
    "-backend-config=prefix=carepath/bootstrap"
  Assert-Exit "Bootstrap state migration"
  Remove-Item (Join-Path $bootstrap "terraform.tfstate*") -ErrorAction SilentlyContinue
}

terraform "-chdir=$stack" init -input=false -reconfigure `
  "-backend-config=bucket=$stateBucket" `
  "-backend-config=prefix=carepath/$Pass"
Assert-Exit "Stack init"
terraform "-chdir=$stack" fmt -check; Assert-Exit "terraform fmt"
terraform "-chdir=$stack" validate; Assert-Exit "terraform validate"

$budgetAccount = if ($SkipBudget) { "" } else { "billingAccounts/$billingId" }
$commonVars = @(
  "-var=project_id=$ProjectId",
  "-var=region=$Region",
  "-var=billing_account=$budgetAccount"
)
if ($Pass -eq "full") {
  $commonVars += "-var=budget_notification_email=$BudgetEmail"
  $commonVars += "-var=enable_database=$($EnableDatabase.IsPresent.ToString().ToLowerInvariant())"
}

# Create only the API and image-repository foundation before the application image exists.
terraform "-chdir=$stack" apply -input=false -auto-approve @commonVars `
  "-target=google_project_service.apis" `
  "-target=google_artifact_registry_repository.containers"
Assert-Exit "Foundation apply"

if ($Pass -eq "cheap" -and -not (Select-String -Path (Join-Path $stack "terraform.tfvars") -Pattern "^\s*iap_principals\s*=" -Quiet -ErrorAction SilentlyContinue)) {
  throw "Set iap_principals in deploy/terraform/cheap/terraform.tfvars (see terraform.tfvars.example)."
}
# Deploy the exact images that were built and checked: resolve tags to immutable digests.
function Find-ImageDigest([string]$Reference) {
  # Windows PowerShell 5.1 turns a native command's stderr into a terminating error under Stop.
  $ErrorActionPreference = "Continue"
  $digest = gcloud artifacts docker images describe $Reference --project $ProjectId `
    --format="value(image_summary.digest)" 2>$null
  if ($LASTEXITCODE -ne 0 -or "$digest".Trim() -notmatch '^sha256:[0-9a-f]{64}$') { return $null }
  return ($Reference -replace ':[^:/]+$', '') + "@" + "$digest".Trim()
}
function Resolve-ImageDigest([string]$Reference) {
  $resolved = Find-ImageDigest $Reference
  if (-not $resolved) { throw "Could not resolve a digest for $Reference" }
  return $resolved
}

# Build an image, then run the security gate on its source: dependency audit, secret scan and
# pinned base images. The image itself is not scanned (scripts/scan-deployed-images.ps1 does that
# by hand). A clean commit that passed is tagged gated-<commit>, and later deploys of that commit
# reuse the gated digest instead of building and checking it again (-Rescan forces both). A working
# tree with uncommitted changes is always built and checked, and never tagged.
$registry = "$Region-docker.pkg.dev/$ProjectId/carepath"
$securityConfig = Join-Path $repoRoot "cloudbuild.security.yaml"
function Publish-GatedImage([string]$SourceRoot, [string]$Name, [string]$Label) {
  $commit = (git -C $SourceRoot rev-parse --short HEAD).Trim()
  $dirty = [bool](git -C $SourceRoot status --porcelain)
  $gatedTag = "$registry/${Name}:gated-$commit"
  if (-not $dirty -and -not $Rescan) {
    $gated = Find-ImageDigest $gatedTag
    if ($gated) {
      Write-Host "$Label image for $commit already passed the security gate; reusing $gated"
      return $gated
    }
  }
  $image = "$registry/${Name}:$commit"
  gcloud builds submit $SourceRoot --tag $image --project $ProjectId | Out-Host
  Assert-Exit "$Label image build"
  $reference = Resolve-ImageDigest $image
  gcloud builds submit $SourceRoot --config $securityConfig --project $ProjectId | Out-Host
  Assert-Exit "$Label security gate"
  if ($dirty) {
    Write-Warning "$Label source has uncommitted changes, so this image is not tagged as gated."
  } else {
    gcloud artifacts docker tags add $reference $gatedTag --project $ProjectId | Out-Host
    Assert-Exit "Tagging the $Label image as gated"
  }
  return $reference
}
$imageRef = Publish-GatedImage $repoRoot "app" "App"
$mcpImageRef = Publish-GatedImage $McpRepoRoot "healthcare-ops-mcp" "MCP"

$imageVars = @("-var=container_image=$imageRef", "-var=mcp_container_image=$mcpImageRef")

# Evaluation release gate (cheap pass): run the v2-cloud evaluation set through the new app
# image before it serves anyone. Targeting the job also applies what it depends on, so the
# internal MCP service moves to the new MCP image first and the gate tests the pair that will
# ship. carepath-demo keeps serving the previous image unless the gate passes; the job exits
# non-zero when any threshold in carepath/evaluation/release_gate.py is missed.
if ($Pass -eq "cheap") {
  terraform "-chdir=$stack" apply -input=false -auto-approve @commonVars @imageVars `
    "-target=google_cloud_run_v2_job.release_gate"
  Assert-Exit "Release gate job apply"
  gcloud run jobs execute carepath-release-gate --region=$Region --project=$ProjectId --wait
  Assert-Exit "Release gate (see the job's logs and BigQuery carepath_eval.release_gate_results)"
}

terraform "-chdir=$stack" apply -input=false -auto-approve @commonVars @imageVars
Assert-Exit "Stack apply"

if ($Pass -eq "full" -and $EnableDatabase) {
  gcloud run jobs execute carepath-migrate --region=$Region --project=$ProjectId --wait
  Assert-Exit "Database migration"
}

& (Join-Path $PSScriptRoot "verify-deployment.ps1") -Pass $Pass -StackPath $stack
