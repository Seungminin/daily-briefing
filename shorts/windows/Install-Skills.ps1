$ErrorActionPreference = 'Stop'
$ShortsRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ShortsRoot '.venv\Scripts\python.exe'
$Installer = Join-Path $env:USERPROFILE '.codex\skills\.system\skill-installer\scripts\install-skill-from-github.py'
$Destination = Join-Path $ShortsRoot '.agents\skills'
$Bundles = @(
    @{Repository='K-Dense-AI/scientific-agent-skills'; Revision='4c84072e38c381581b8217a314211d24cc20a4d3'; Names=@('paper-lookup','scientific-critical-thinking','scientific-visualization')},
    @{Repository='heygen-com/hyperframes'; Revision='163b6beda5eda040537a3e5da71165b466b509bd'; Names=@('hyperframes','hyperframes-cli')}
)
foreach ($Bundle in $Bundles) {
    $Paths = @($Bundle.Names | Where-Object { -not (Test-Path -LiteralPath (Join-Path $Destination $_)) } | ForEach-Object { "skills/$_" })
    if ($Paths.Count -gt 0) {
        & $Python $Installer --repo $Bundle.Repository --ref $Bundle.Revision --path @Paths --dest $Destination
        if ($LASTEXITCODE) { throw "Skill installation failed for $($Bundle.Repository)." }
    }
}
