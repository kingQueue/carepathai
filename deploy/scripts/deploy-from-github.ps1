# Run deploy-release.ps1 from GitHub Actions without publishing its output.
#
# The repository's Actions logs are public and Terraform prints enrolled users' emails, so the
# full output goes to a file in the private state bucket. Only the lines matched below are shown.
param(
  [Parameter(Mandatory = $true)][ValidatePattern('^v\d+\.\d+\.\d+$')][string]$Tag,
  [Parameter(Mandatory = $true)][string]$ProjectId
)
$ErrorActionPreference = "Stop"
$bucket = "gs://$ProjectId-carepath-tfstate/carepath"
$settings = Join-Path $PSScriptRoot "..\terraform\cheap\terraform.tfvars"
$temp = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [IO.Path]::GetTempPath() }
$log = Join-Path $temp "deploy.log"

# cmd does the redirecting: Windows PowerShell 5.1 turns redirected native stderr into errors.
function Invoke-Quiet([string]$Command, [string]$Output) {
  cmd.exe /d /c "$Command > `"$Output`" 2>&1"
  return $LASTEXITCODE
}

function Write-Summary([string]$Text) {
  Write-Host $Text
  if ($env:GITHUB_STEP_SUMMARY) { Add-Content -Path $env:GITHUB_STEP_SUMMARY -Value $Text -Encoding utf8 }
}

$copied = Invoke-Quiet "gcloud.cmd storage cp `"$bucket/settings/terraform.tfvars`" `"$settings`"" (Join-Path $temp "settings.log")
if ($copied -ne 0) {
  throw "Could not read the deploy settings. Run deploy/scripts/setup-github-deploy.ps1 on your PC."
}

Write-Host "Deploying $Tag. This takes about 20 minutes and prints its result at the end."
$script = Join-Path $PSScriptRoot "deploy-release.ps1"
$exit = Invoke-Quiet ("powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$script`" " +
  "-Tag $Tag -ProjectId $ProjectId -SkipBudget") $log

$run = if ($env:GITHUB_RUN_ID) { "$env:GITHUB_RUN_ID-$env:GITHUB_RUN_ATTEMPT" } else { "manual" }
$saved = "$bucket/deploy-logs/$Tag-$run.log"
$uploaded = Invoke-Quiet "gcloud.cmd storage cp `"$log`" `"$saved`"" (Join-Path $temp "upload.log")

$shown = '^(Release v|  (app|MCP) commit |(App|MCP) image for |Verified |Deployed v)' +
  '|failed with exit code \d+|\(exit code \d+\)|^Deployment blocked: |^No published GitHub release'
Get-Content $log | Where-Object { $_ -cmatch $shown } | ForEach-Object {
  Write-Host ($_ -replace '[^\s"'':=]+@[^\s"'']+\.[^\s"'']+', '[email]')
}
if ($uploaded -eq 0) { Write-Host "Full log (private): gcloud storage cat $saved" }
else { Write-Warning "The full log could not be saved to the private bucket." }

if ($exit -ne 0) {
  Write-Summary "**$Tag was not fully deployed.** The app keeps its old version unless the release gate had already passed. Full log (private): ``gcloud storage cat $saved``"
  exit 1
}
Write-Summary "**$Tag is live** on Google Cloud."
