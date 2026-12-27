param(
  [Parameter(Mandatory = $true)][ValidateSet("cheap", "full")][string]$Pass,
  [Parameter(Mandatory = $true)][string]$StackPath
)
$ErrorActionPreference = "Stop"
$outputs = terraform "-chdir=$StackPath" output -json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw "terraform output failed." }
$url = if ($Pass -eq "cheap") { $outputs.service_url.value } else { $outputs.frontend_url.value }

# Status and Location of one request without following redirects. HttpWebRequest behaves the
# same in Windows PowerShell 5.1 and PowerShell 7 (Invoke-WebRequest throws on a 302 in 5.1).
function Get-Status([string]$Uri) {
  $request = [System.Net.HttpWebRequest]::Create($Uri)
  $request.AllowAutoRedirect = $false
  $request.Timeout = 60000
  try {
    $response = $request.GetResponse()
  } catch [System.Net.WebException] {
    $response = $_.Exception.Response
    if (-not $response) { throw }
  }
  try {
    return @{ Code = [int]$response.StatusCode; Location = [string]$response.Headers["Location"] }
  } finally {
    $response.Close()
  }
}

if ($Pass -eq "cheap") {
  # The app sits behind Identity-Aware Proxy. Scripts cannot get through it in a project without
  # an organization (IAP refuses to allow-list gcloud's OAuth client), so check from outside:
  # anonymous callers must be sent to Google sign-in, and the MCP service must not answer at all.
  $anonymous = Get-Status "$url/api/v1/health"
  if ($anonymous.Code -ne 302 -or $anonymous.Location -notmatch '^https://accounts\.google\.com/') {
    throw ("Expected IAP to redirect anonymous callers to Google sign-in, got HTTP " +
      "$($anonymous.Code). A 502 that says 'Empty Google Account OAuth client' means IAP still " +
      "needs a custom OAuth client (see docs/google-cloud.md, Cloud security controls).")
  }
  $mcpUrl = $outputs.mcp_service_url.value
  if ($mcpUrl) {
    $mcp = Get-Status "$mcpUrl/healthz"
    if ($mcp.Code -lt 400) { throw "The MCP service answered a public request (HTTP $($mcp.Code))." }
  }
  Write-Host "IAP redirects anonymous callers to sign-in; the MCP service is not publicly reachable."
  Write-Host "Sign in at $url/workflow with an enrolled account to finish the check."
} else {
  $response = Invoke-RestMethod "$url/api/v1/health"
  if ($response.status -ne "ok") { throw "Health check failed for $url" }
}

$minimum = if ($Pass -eq "cheap") {
  $outputs.minimum_instances.value
} else {
  $outputs.all_cloud_run_minimum_instances.value
}
if ($minimum -ne 0) { throw "Deployment violates the scale-to-zero requirement." }
Write-Host "Verified $Pass deployment at $url with minimum instances set to zero."
