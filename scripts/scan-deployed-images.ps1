# Rescan the images Cloud Run is serving right now for vulnerabilities published since they
# were built. Automatic Artifact Registry scanning is off (deploy.ps1 scans each new image once),
# so run this by hand, for example before a demo. Each image scan is billed (about $0.26).
param(
  [string]$ProjectId = "carepathai-516523",
  [string]$Region = "us-central1",
  [string[]]$Services = @("carepath-demo", "healthcare-ops-mcp")
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$gcloud = (Get-Command gcloud.cmd -CommandType Application -ErrorAction SilentlyContinue |
  Select-Object -First 1).Source
if (-not $gcloud) { $gcloud = "gcloud" }

$failed = @()
foreach ($service in $Services) {
  $image = (& $gcloud run services describe $service --region $Region --project $ProjectId `
    --format="value(spec.template.spec.containers[0].image)").Trim()
  if ($LASTEXITCODE -ne 0 -or -not $image) { throw "Could not read the image for $service." }
  Write-Host "Scanning $service ($image)"
  & $gcloud builds submit --no-source --config (Join-Path $repoRoot "cloudbuild.scan.yaml") `
    --project $ProjectId --substitutions "_IMAGE=$image" | Out-Host
  if ($LASTEXITCODE -ne 0) { $failed += $service }
}
if ($failed) {
  throw "Critical or High vulnerabilities (or a scan error) for: $($failed -join ', '). Run scripts/pin_base_images.py, then deploy."
}
Write-Host "No Critical or High vulnerabilities in the deployed images."
