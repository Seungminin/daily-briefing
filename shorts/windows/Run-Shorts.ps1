$ErrorActionPreference = 'Stop'
$ShortsRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $ShortsRoot
$env:PYTHONUTF8 = '1'
$Python = Join-Path $ShortsRoot '.venv\Scripts\python.exe'
& $Python -B -m shorts_agent run
exit $LASTEXITCODE
