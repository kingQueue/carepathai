param(
  [Parameter(Mandatory = $true)][ValidateSet("cheap", "full")][string]$Pass,
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [Parameter(Mandatory = $true)][string]$BillingAccount,
  [string]$Region = "us-central1",
  [string]$BudgetEmail = "",
  [switch]$EnableDatabase,
  [string]$McpRepoRoot = ""
)

$ErrorActionPreference = "Stop"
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
gcloud config set project $ProjectId | Out-Null
gcloud services enable serviceusage.googleapis.com cloudresourcemanager.googleapis.com `
  --project=$ProjectId | Out-Null

terraform "-chdir=$bootstrap" init -backend=false -input=false
terraform "-chdir=$bootstrap" apply -input=false -auto-approve `
  -var="project_id=$ProjectId" -var="region=$Region"
$stateBucket = terraform "-chdir=$bootstrap" output -raw state_bucket
terraform "-chdir=$bootstrap" init -input=false -migrate-state -force-copy `
  -backend-config="bucket=$stateBucket" `
  -backend-config="prefix=carepath/bootstrap"

terraform "-chdir=$stack" init -input=false -reconfigure `
  -backend-config="bucket=$stateBucket" `
  -backend-config="prefix=carepath/$Pass"
terraform "-chdir=$stack" fmt -check
terraform "-chdir=$stack" validate

$commonVars = @(
  "-var=project_id=$ProjectId",
  "-var=region=$Region",
  "-var=billing_account=billingAccounts/$billingId"
)
if ($Pass -eq "full") {
  $commonVars += "-var=budget_notification_email=$BudgetEmail"
  $commonVars += "-var=enable_database=$($EnableDatabase.IsPresent.ToString().ToLowerInvariant())"
}

# Create only the API and image-repository foundation before the application image exists.
terraform "-chdir=$stack" apply -input=false -auto-approve @commonVars `
  -target=google_project_service.apis `
  -target=google_artifact_registry_repository.containers

$image = "$Region-docker.pkg.dev/$ProjectId/carepath/app:$((git -C $repoRoot rev-parse --short HEAD).Trim())"
$mcpImage = "$Region-docker.pkg.dev/$ProjectId/carepath/healthcare-ops-mcp:$((git -C $McpRepoRoot rev-parse --short HEAD).Trim())"
if ($Pass -eq "cheap" -and -not (Select-String -Path (Join-Path $stack "terraform.tfvars") -Pattern "iap_principals" -Quiet -ErrorAction SilentlyContinue)) {
  throw "Set iap_principals in deploy/terraform/cheap/terraform.tfvars (see terraform.tfvars.example)."
}
gcloud builds submit $repoRoot --tag $image --project $ProjectId
gcloud builds submit $McpRepoRoot --tag $mcpImage --project $ProjectId

# Deploy the exact images that were built and scanned: resolve tags to immutable digests.
function Resolve-ImageDigest([string]$Reference) {
  $digest = (gcloud artifacts docker images describe $Reference --project $ProjectId `
    --format="value(image_summary.digest)").Trim()
  if ($digest -notmatch '^sha256:[0-9a-f]{64}$') { throw "Could not resolve a digest for $Reference" }
  return ($Reference -replace ':[^:/]+$', '') + "@" + $digest
}
$imageRef = Resolve-ImageDigest $image
$mcpImageRef = Resolve-ImageDigest $mcpImage

# Security gate: dependency audit, secret scan and image vulnerability scan, per repository.
$securityConfig = Join-Path $repoRoot "cloudbuild.security.yaml"
gcloud builds submit $repoRoot --config $securityConfig --project $ProjectId `
  --substitutions "_IMAGE=$imageRef"
gcloud builds submit $McpRepoRoot --config $securityConfig --project $ProjectId `
  --substitutions "_IMAGE=$mcpImageRef"

terraform "-chdir=$stack" apply -input=false -auto-approve @commonVars `
  -var="container_image=$imageRef" -var="mcp_container_image=$mcpImageRef"

if ($Pass -eq "full" -and $EnableDatabase) {
  gcloud run jobs execute carepath-migrate --region=$Region --project=$ProjectId --wait
}

& (Join-Path $PSScriptRoot "verify-deployment.ps1") -Pass $Pass -StackPath $stack
