<#
.SYNOPSIS
  Convenience entry point: DeepSeek export -> Nowledge Mem import (Windows / PowerShell).

.EXAMPLE
  .\run_import.ps1 -Mode inspect            # auto-find newest DeepSeek export in Downloads, show structure only
  .\run_import.ps1 -Mode import -File "D:\exports\deepseek_crawl_2026-11-17.json" -Limit 3
  .\run_import.ps1 -Mode convert -File "D:\exports\deepseek_crawl_2026-11-17.json"

.NOTES
  -Mode inspect may auto-select a file from -SearchPath. State-changing modes
  (convert / import) require an explicit -File path.
#>
param(
    [ValidateSet('inspect', 'convert', 'import')] [string]$Mode = 'inspect',
    [string]$File,
    [string]$SearchPath = "$env:USERPROFILE\Downloads",
    [int]$Limit = 0,
    [string]$Space,
    [switch]$Stamp,
    [switch]$Md,
    [switch]$Library,
    [switch]$Distill,
    [switch]$DryRun,
    [switch]$Force,
    [switch]$IncludeThink,
    [switch]$IncludeTools,
    [switch]$MainBranch,
    [switch]$Attachments
)

$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $here 'deepseek_to_mem.py'
if (-not (Test-Path $py)) { Write-Error "Cannot find $py"; exit 1 }

if (-not $File -and $Mode -ne 'inspect') {
    Write-Host "-Mode $Mode requires an explicit -File <path>."
    Write-Host "Auto-selecting from $SearchPath is only allowed for -Mode inspect (read-only)."
    Write-Host "Use -Mode inspect to list candidates, then re-run with -File <path>."
    exit 2
}

if (-not $File) {
    $patterns = @('deepseek*export*', '*export*deepseek*', 'deepseek_crawl*', 'conversations*.json', '*deepseek*.json', '*deepseek*.zip')
    $found = @()
    foreach ($p in $patterns) {
        $found += Get-ChildItem -Path $SearchPath -Filter $p -File -ErrorAction SilentlyContinue
    }
    $found = $found | Sort-Object LastWriteTime -Descending | Select-Object -Unique
    if ($found.Count -eq 0) {
        Write-Host "No DeepSeek export file found in $SearchPath"
        Write-Host "Run ds2m.official() or ds2m.crawl() in the chat.deepseek.com console first,"
        Write-Host "or pass -File <path> explicitly."
        exit 2
    }
    Write-Host "Candidate export files (newest first):"
    $found | Select-Object -First 5 | ForEach-Object {
        Write-Host ("  {0}  {1}  {2:N0} KB" -f $_.Name, $_.LastWriteTime, ($_.Length / 1KB))
    }
    $File = $found[0].FullName
    Write-Host ""
    Write-Host "Using: $File"
    Write-Host ""
}

$argsList = @($py, $File)
switch ($Mode) {
    'inspect' { $argsList += '--inspect' }
    'convert' { $argsList += '--convert' }
    'import'  { $argsList += '--import' }
}
if ($Limit)   { $argsList += @('--limit', $Limit) }
if ($Space)   { $argsList += @('--space', $Space) }
if ($Stamp)   { $argsList += '--stamp' }
if ($Md)      { $argsList += '--md' }
if ($Library) { $argsList += '--library' }
if ($Distill) { $argsList += '--distill' }
if ($DryRun)  { $argsList += '--dry-run' }
if ($Force)   { $argsList += '--force' }
if ($IncludeThink)   { $argsList += '--include-think' }
if ($IncludeTools)   { $argsList += '--include-tools' }
if ($MainBranch)     { $argsList += '--main-branch' }
if ($Attachments)    { $argsList += '--attachments' }

Write-Host ("python " + ($argsList -join ' '))
& python @argsList
