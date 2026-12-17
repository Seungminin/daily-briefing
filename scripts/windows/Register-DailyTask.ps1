[CmdletBinding()]
param([string]$TaskName = 'AI-Daily-Briefing', [switch]$EnableAfterValidation, [switch]$InteractiveSession)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ((Get-TimeZone).Id -ne 'Korea Standard Time') { throw 'Set-TimeZone -Id "Korea Standard Time" in elevated PowerShell, then retry.' }
$Script = Join-Path $PSScriptRoot 'Run-Daily.ps1'
$Action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File `"$Script`"" -WorkingDirectory $ProjectRoot
$RegisteredAt = Get-Date
$FirstRun = $RegisteredAt.Date.AddHours(8).AddMinutes(30)
if ($FirstRun -le $RegisteredAt) { $FirstRun = $FirstRun.AddDays(1) }
$Trigger = New-ScheduledTaskTrigger -Daily -At $FirstRun
$Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 2) -Disable:(-not $EnableAfterValidation)
$Account = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
if ($InteractiveSession) {
    $Principal = New-ScheduledTaskPrincipal -UserId $Account -LogonType Interactive -RunLevel Limited
    $Task = New-ScheduledTask -Action $Action -Trigger $Trigger -Settings $Settings -Principal $Principal
    Register-ScheduledTask -TaskName $TaskName -InputObject $Task -Force | Out-Null
} else {
    # Password stored by Windows Task Scheduler, never in a file, log or argv.
    # Use this same account's ChatGPT login and offline-available Drive workbook.
    $Credential = Get-Credential -UserName $Account -Message 'Windows task account password (not your ChatGPT/Slack password)'
    if ($Credential.UserName -ne $Account) { throw 'Use the current account; Claude logins and workbook belong to it.' }
    $Password = $Credential.GetNetworkCredential().Password
    try {
        Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -User $Account -Password $Password -RunLevel Limited -Force | Out-Null
    } finally { $Password = $null; $Credential = $null }
}
Write-Host "Updated one task '$TaskName'. Enabled=$([bool]$EnableAfterValidation). Keep it disabled until server acceptance and Mac schedule cutover."
Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName,State
