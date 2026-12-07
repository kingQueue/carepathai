param(
  [Parameter(Mandatory = $true)][ValidateSet("cheap", "full")][string]$Pass,
  [Parameter(Mandatory = $true)][string]$StackPath
)
$ErrorActionPreference = "Stop"
$outputs = terraform "-chdir=$StackPath" output -json | ConvertFrom-Json
$url = if ($Pass -eq "cheap") { $outputs.service_url.value } else { $outputs.frontend_url.value }
$headers = @{}
if ($Pass -eq "cheap") {
  # The cheap service sits behind Identity-Aware Proxy; an enrolled account's gcloud identity
  # token is accepted for programmatic calls (see google_iap_settings in the stack).
  $headers.Authorization = "Bearer $((gcloud auth print-identity-token).Trim())"
}
$response = Invoke-RestMethod "$url/api/v1/health" -Headers $headers
if ($response.status -ne "ok") { throw "Health check failed for $url" }
$minimum = if ($Pass -eq "cheap") {
  $outputs.minimum_instances.value
} else {
  $outputs.all_cloud_run_minimum_instances.value
}
if ($minimum -ne 0) { throw "Deployment violates the scale-to-zero requirement." }
Write-Host "Verified $Pass deployment at $url with minimum instances set to zero."
