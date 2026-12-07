[CmdletBinding()]
param([switch]$Enable)

$ErrorActionPreference = 'Stop'
$ShortsRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ShortsRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Shorts Python environment is missing.' }
if ($Enable) {
    Push-Location -LiteralPath $ShortsRoot
    try {
        & $Python -B -m shorts_agent doctor
        if ($LASTEXITCODE) { throw 'Finish configuring shorts/.env before enabling this task.' }
    } finally { Pop-Location }
}
$Name = 'AI-Research-Shorts'
$User = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Script = Join-Path $PSScriptRoot 'Run-Shorts.ps1'
$Action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File `"$Script`"" -WorkingDirectory $ShortsRoot
$Principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
$Triggers = @(
    (New-ScheduledTaskTrigger -AtLogOn -User $User)
    (New-ScheduledTaskTrigger -Daily -At ((Get-Date).Date.AddHours(8).AddMinutes(30)))
)
$Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 2) -StartWhenAvailable -WakeToRun -Disable:(-not $Enable)
$Task = New-ScheduledTask -Action $Action -Trigger $Triggers -Settings $Settings -Principal $Principal
Register-ScheduledTask -TaskName $Name -InputObject $Task -Force | Out-Null
if ($Enable) { Start-ScheduledTask -TaskName $Name }
Get-ScheduledTask -TaskName $Name | Select-Object TaskName, State
