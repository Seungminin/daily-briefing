[CmdletBinding()]
param([switch]$NoDelivery, [switch]$ExistingOnly)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $ProjectRoot
$env:PYTHONUTF8 = '1'
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
New-Item -ItemType Directory -Path (Join-Path $ProjectRoot 'logs') -Force | Out-Null
$LogPath = Join-Path $ProjectRoot ('logs\task-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
try {
    if (-not (Test-Path $Python)) { throw 'Run Setup.ps1 first' }
    $RunArgs = @('-m','briefing.runner')
    if (-not $NoDelivery) { $RunArgs += '--deliver' }
    if ($ExistingOnly) { $RunArgs += '--existing-only' }
    & $Python @RunArgs *> $LogPath
    $Result = $LASTEXITCODE
    Get-Content -LiteralPath $LogPath
    exit $Result
} catch {
    # No credentials or environment values in wrapper failure logs.
    'Task wrapper failed; check installation and Python runner logs.' | Add-Content -LiteralPath $LogPath
    exit 1
}
