param(
  [Parameter(Mandatory = $true)][ValidateSet("cheap", "full")][string]$Pass,
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [Parameter(Mandatory = $true)][string]$BillingAccount,
  [string]$Region = "us-central1",
  [switch]$EnableDatabase
)
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$stack = Join-Path $repoRoot "deploy\terraform\$Pass"
$billing = $BillingAccount -replace "^billingAccounts/", ""
$vars = @(
  "-var=project_id=$ProjectId", "-var=region=$Region",
  "-var=billing_account=billingAccounts/$billing"
)
if ($Pass -eq "full") {
  $vars += "-var=enable_database=$($EnableDatabase.IsPresent.ToString().ToLowerInvariant())"
}
terraform "-chdir=$stack" destroy -input=false @vars
