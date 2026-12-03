[CmdletBinding()]
param([string]$ProjectRoot = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $ProjectRoot
if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw 'Install Python 3.11+ with Python Launcher (py).' }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { throw 'Install Node.js LTS and restart PowerShell.' }
if (-not (Get-Command codex -ErrorAction SilentlyContinue)) { throw 'Codex CLI must be installed for this Windows account.' }
& py -3 -m venv .venv
if ($LASTEXITCODE) { throw 'venv creation failed' }
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
& $Python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw 'Python dependencies failed' }
& npm.cmd ci --ignore-scripts
if ($LASTEXITCODE) { throw 'npm ci failed' }
& npx.cmd playwright install chromium
if ($LASTEXITCODE) { throw 'Chromium install failed' }
# CSS embeds these exact bundled fonts; no interactive font installer required.
foreach ($Font in 'Pretendard-Regular.otf','Pretendard-Bold.otf') {
    if (-not (Test-Path (Join-Path $ProjectRoot "assets\fonts\$Font"))) { throw "Missing bundled font: $Font" }
}
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host 'Created blank .env. Fill it locally; never paste tokens in chat.' }
# Limit local secret access to current account and SYSTEM. No secret in argv.
$Account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe (Join-Path $ProjectRoot '.env') /inheritance:r /grant:r "${Account}:(F)" 'SYSTEM:(F)' | Out-Null
if ($LASTEXITCODE) { throw '.env ACL update failed' }
& $Python scripts/install_skills.py
if ($LASTEXITCODE) { throw 'Skill installation failed' }
& $Python -m unittest discover -s tests -v
if ($LASTEXITCODE) { throw 'Tests failed' }
Write-Host 'Setup done. Next: codex login --device-auth; python -m briefing.doctor; restore runtime; manual pipeline test. No schedule created.'
