param(
  [Parameter(Mandatory = $true)][string]$ProjectId,
  [Parameter(Mandatory = $true)][string]$BillingAccount,
  [string]$Region = "us-central1",
  [string]$BudgetEmail = "",
  [switch]$EnableDatabase
)
& (Join-Path $PSScriptRoot "deploy.ps1") -Pass full -ProjectId $ProjectId `
  -BillingAccount $BillingAccount -Region $Region -BudgetEmail $BudgetEmail `
  -EnableDatabase:$EnableDatabase
