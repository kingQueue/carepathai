param(
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [Parameter(Mandatory = $true)][string]$BillingAccount,
  [string]$Region = "us-central1",
  [switch]$SkipBudget,
  [switch]$Rescan
)
& (Join-Path $PSScriptRoot "deploy.ps1") -Pass cheap -ProjectId $ProjectId `
  -BillingAccount $BillingAccount -Region $Region -SkipBudget:$SkipBudget -Rescan:$Rescan
