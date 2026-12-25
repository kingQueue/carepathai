# Let the release workflow deploy to Google Cloud. Run once on your PC as the project owner, and
# again with -SettingsOnly whenever deploy/terraform/cheap/terraform.tfvars changes.
#
# No key is created. Google accepts only a short-lived identity from this repository's
# release.yml, on the release branch, in the "production" environment.
#
# The deploy account can update the services, but it has no role that changes who has access to
# the project, who may sign in to the app (iap_principals), or creates service accounts. Deploy a
# change to any of those from your PC.
param(
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [switch]$SettingsOnly
)
$ErrorActionPreference = "Stop"
# Numeric IDs: a name could be taken over by someone else after a rename, an ID cannot.
$repository = "kingQueue/carepathai"
$repositoryId = "1477112040"
$ownerId = "274365337"
$pool = "github"
$provider = "carepathai"
$account = "carepath-github-deploy@$ProjectId.iam.gserviceaccount.com"
$stateBucket = "gs://$ProjectId-carepath-tfstate"

# Windows PowerShell 5.1 turns a native command's stderr into a terminating error under Stop.
function Invoke-Gcloud([string]$Step, [string[]]$Arguments, [int]$Attempts = 1) {
  $ErrorActionPreference = "Continue"
  for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
    $output = & gcloud.cmd @Arguments "--project=$ProjectId" 2>&1
    if ($LASTEXITCODE -eq 0) { Write-Host "  ok  $Step"; return }
    if ($attempt -lt $Attempts) { Start-Sleep -Seconds 10 }
  }
  $output | ForEach-Object { Write-Host "      $_" }
  throw "$Step failed."
}
function Test-Gcloud([string[]]$Arguments) {
  $ErrorActionPreference = "Continue"
  & gcloud.cmd @Arguments "--project=$ProjectId" 2>&1 | Out-Null
  return $LASTEXITCODE -eq 0
}

$settings = Join-Path $PSScriptRoot "..\terraform\cheap\terraform.tfvars"
if (-not (Test-Path $settings)) { throw "Missing $settings (see terraform.tfvars.example)." }
Invoke-Gcloud "Copy the deploy settings to the private state bucket" @(
  "storage", "cp", $settings, "$stateBucket/carepath/settings/terraform.tfvars")
if ($SettingsOnly) { return }

Invoke-Gcloud "Turn on the APIs the sign-in needs" @(
  "services", "enable", "cloudbilling.googleapis.com", "cloudresourcemanager.googleapis.com",
  "iam.googleapis.com", "iamcredentials.googleapis.com", "serviceusage.googleapis.com",
  "sts.googleapis.com")

if (-not (Test-Gcloud @("iam", "service-accounts", "describe", $account))) {
  Invoke-Gcloud "Create the deploy account" @(
    "iam", "service-accounts", "create", "carepath-github-deploy",
    "--display-name=CarePath deploys from GitHub Actions")
}

$roles = @(
  "roles/viewer",                              # Terraform reads; build logs
  "roles/iam.securityReviewer",                # Terraform reads access rules
  "roles/serviceusage.serviceUsageAdmin",
  "roles/artifactregistry.admin",
  "roles/cloudbuild.builds.editor",
  "roles/run.admin",
  "roles/compute.networkUser",
  "roles/storage.admin",                       # build uploads, state, log bucket
  "roles/bigquery.dataOwner",
  "roles/logging.configWriter",
  "roles/monitoring.editor",
  "roles/secretmanager.secretAccessor"         # Terraform reads the secrets it manages
)
foreach ($role in $roles) {
  Invoke-Gcloud "Grant $role" @(
    "projects", "add-iam-policy-binding", $ProjectId, "--member=serviceAccount:$account",
    "--role=$role", "--condition=None", "--format=none") -Attempts 6
}

$ErrorActionPreference = "Continue"
$number = "$(& gcloud.cmd projects describe $ProjectId '--format=value(projectNumber)' 2>$null)".Trim()
$ErrorActionPreference = "Stop"
if ($number -notmatch '^\d+$') { throw "Could not read the project number." }

# Deploying a service means acting as the account it runs under, and a build as the build account.
foreach ($runtime in @("carepath-cheap-app@$ProjectId.iam.gserviceaccount.com",
    "healthcare-ops-mcp@$ProjectId.iam.gserviceaccount.com",
    "$number-compute@developer.gserviceaccount.com")) {
  Invoke-Gcloud "Let it deploy as $runtime" @(
    "iam", "service-accounts", "add-iam-policy-binding", $runtime,
    "--member=serviceAccount:$account", "--role=roles/iam.serviceAccountUser", "--format=none")
}

if (-not (Test-Gcloud @("iam", "workload-identity-pools", "describe", $pool, "--location=global"))) {
  Invoke-Gcloud "Create the identity pool" @(
    "iam", "workload-identity-pools", "create", $pool, "--location=global",
    "--display-name=GitHub Actions")
}
# A flags file, because cmd.exe would read the && in the condition as its own.
$flags = @{
  "--location"               = "global"
  "--workload-identity-pool" = $pool
  "--issuer-uri"             = "https://token.actions.githubusercontent.com"
  "--attribute-mapping"      = "google.subject=assertion.sub,attribute.repository_id=assertion.repository_id"
  "--attribute-condition"    = (@(
      "assertion.repository_id == '$repositoryId'",
      "assertion.repository_owner_id == '$ownerId'",
      "assertion.ref == 'refs/heads/release'",
      "assertion.environment == 'production'",
      "assertion.workflow_ref == '$repository/.github/workflows/release.yml@refs/heads/release'"
    ) -join " && ")
}
$flagsFile = [IO.Path]::GetTempFileName()
try {
  # Without a byte-order mark, which Set-Content -Encoding utf8 would add.
  [IO.File]::WriteAllText($flagsFile, ($flags | ConvertTo-Json))
  $verb = if (Test-Gcloud @("iam", "workload-identity-pools", "providers", "describe", $provider,
        "--location=global", "--workload-identity-pool=$pool")) { "update-oidc" } else { "create-oidc" }
  Invoke-Gcloud "Accept only this repository's release workflow" @(
    "iam", "workload-identity-pools", "providers", $verb, $provider, "--flags-file=$flagsFile")
} finally {
  Remove-Item $flagsFile -ErrorAction SilentlyContinue
}
$poolName = "projects/$number/locations/global/workloadIdentityPools/$pool"
Invoke-Gcloud "Let that workflow use the deploy account" @(
  "iam", "service-accounts", "add-iam-policy-binding", $account,
  "--role=roles/iam.workloadIdentityUser", "--format=none",
  "--member=principalSet://iam.googleapis.com/$poolName/attribute.repository_id/$repositoryId") -Attempts 6

Write-Host ""
Write-Host "Google Cloud is ready. Last step, on GitHub:"
Write-Host "  https://github.com/$repository/settings/variables/actions/new"
Write-Host "  Name   GCP_WORKLOAD_IDENTITY_PROVIDER"
Write-Host "  Value  $poolName/providers/$provider"
