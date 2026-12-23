# Deploy one published GitHub release to Google Cloud (cheap stack).
#
# The tag, not the working folder, decides what ships: the script checks out the tagged commit in
# a temporary folder and runs that commit's own deploy.ps1, with its security and release gates.
# Local edits and other branches cannot get into the deploy. -CheckOnly stops before Google Cloud.
param(
  [Parameter(Mandatory = $true)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
  [Parameter(Mandatory = $true)][string]$ProjectId,
  # Read from the project when left out.
  [string]$BillingAccount = "",
  [string]$Region = "us-central1",
  [string]$McpRepoRoot = "",
  [switch]$SkipBudget,
  [switch]$Rescan,
  [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not $McpRepoRoot) {
  $McpRepoRoot = Join-Path (Split-Path $repoRoot -Parent) "healthcare_ops_mcp"
}

# Windows PowerShell 5.1 turns a native command's stderr into a terminating error under Stop,
# so run native commands under Continue and check their exit code instead.
function Invoke-Native([string]$Step, [scriptblock]$Command) {
  $ErrorActionPreference = "Continue"
  $output = & $Command 2>$null
  if ($LASTEXITCODE -ne 0) { throw "$Step (exit code $LASTEXITCODE)." }
  return $output
}

# --- The release: published on GitHub, and its tag on the release branch.
Invoke-Native "Could not fetch the release branch" {
  git -C $repoRoot fetch --quiet origin "+refs/heads/release:refs/remotes/origin/release"
} | Out-Null
Invoke-Native "$Tag is not on GitHub, or a different local tag has that name. Publish the draft release first" {
  git -C $repoRoot fetch --quiet origin "refs/tags/${Tag}:refs/tags/${Tag}"
} | Out-Null
$commit = Invoke-Native "Could not read $Tag" { git -C $repoRoot rev-parse "refs/tags/$Tag^{commit}" }
Invoke-Native "$Tag is not on the release branch" {
  git -C $repoRoot merge-base --is-ancestor $commit "origin/release"
} | Out-Null

$remote = Invoke-Native "Could not read the origin remote" { git -C $repoRoot remote get-url origin }
if ($remote -notmatch 'github\.com[:/](?<slug>[^/]+/[^/]+?)(\.git)?$') {
  throw "origin is not a GitHub repository."
}
$slug = $Matches["slug"]
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
try {
  # Anonymous callers get 404 for a draft.
  $release = Invoke-RestMethod "https://api.github.com/repos/$slug/releases/tags/$Tag" -TimeoutSec 30
} catch {
  throw "No published GitHub release for $Tag in ${slug}: $($_.Exception.Message)"
}
if ($release.prerelease) { throw "$Tag is marked as a pre-release." }

# --- The MCP server ships with it, from the pushed main branch of its own repository.
if (Invoke-Native "Could not read $McpRepoRoot" { git -C $McpRepoRoot status --porcelain }) {
  throw "$McpRepoRoot has uncommitted changes. Commit or stash them before deploying a release."
}
Invoke-Native "Could not fetch the MCP repository" {
  git -C $McpRepoRoot fetch --quiet origin "+refs/heads/main:refs/remotes/origin/main"
} | Out-Null
$mcpCommit = Invoke-Native "Could not read the MCP commit" { git -C $McpRepoRoot rev-parse HEAD }
$mcpMain = Invoke-Native "Could not read the MCP main branch" { git -C $McpRepoRoot rev-parse origin/main }
if ($mcpCommit -ne $mcpMain) { throw "$McpRepoRoot is not at origin/main. Push or pull it first." }

# --- Settings and tools.
$settings = Join-Path $repoRoot "deploy\terraform\cheap\terraform.tfvars"
if (-not (Test-Path $settings)) { throw "Missing $settings (see terraform.tfvars.example)." }
if (-not (Get-Command terraform -ErrorAction SilentlyContinue)) {
  $bundled = Get-ChildItem (Join-Path $repoRoot ".tools\terraform-*\terraform.exe") -ErrorAction SilentlyContinue |
    Sort-Object { [version]($_.Directory.Name -replace '^terraform-', '') } | Select-Object -Last 1
  if (-not $bundled) { throw "terraform is required. Install it before running this script." }
  $env:Path = "$($bundled.DirectoryName);$env:Path"
}

Write-Host "Release $Tag"
Write-Host "  app commit  $commit"
Write-Host "  MCP commit  $mcpCommit"
Write-Host "  notes       $($release.html_url)"
Write-Host "  target      $ProjectId ($Region)"
if ($CheckOnly) {
  Write-Host "Checks passed. Nothing was deployed (-CheckOnly)."
  return
}

if (-not $BillingAccount) {
  $BillingAccount = Invoke-Native "Could not read the project's billing account; pass -BillingAccount" {
    gcloud.cmd billing projects describe $ProjectId --format="value(billingAccountName)"
  }
  if (-not $BillingAccount) { throw "The project has no billing account. Pass -BillingAccount." }
}

$checkout = Join-Path ([IO.Path]::GetTempPath()) "carepath-$Tag-$([Guid]::NewGuid().ToString('N').Substring(0, 6))"
Invoke-Native "Could not check out $Tag" {
  git -C $repoRoot worktree add --quiet --detach $checkout $commit
} | Out-Null
try {
  # Git ignores both, so the checkout still counts as clean.
  Copy-Item $settings (Join-Path $checkout "deploy\terraform\cheap\terraform.tfvars")
  & (Join-Path $checkout "deploy\scripts\deploy.ps1") -Pass cheap -ProjectId $ProjectId `
    -BillingAccount $BillingAccount -Region $Region -McpRepoRoot $McpRepoRoot `
    -SkipBudget:$SkipBudget -Rescan:$Rescan

  # Name the image after the release, so Artifact Registry shows which version is running.
  $short = Invoke-Native "Could not read the commit" { git -C $checkout rev-parse --short HEAD }
  $image = "$Region-docker.pkg.dev/$ProjectId/carepath/app"
  Invoke-Native "Deployed, but could not tag the image as $Tag" {
    gcloud.cmd artifacts docker tags add "${image}:gated-$short" "${image}:$Tag" --project $ProjectId
  } | Out-Null
  Write-Host "Deployed $Tag ($commit)."
} finally {
  $ErrorActionPreference = "Continue"
  git -C $repoRoot worktree remove --force $checkout 2>$null
}
