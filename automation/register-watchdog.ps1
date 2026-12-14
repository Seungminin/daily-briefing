# Watchdog 작업 스케줄러 등록 스크립트 — 최종 승인 전에는 실행하지 않는다.
# - 트리거: chochoa 로그온 시 (재부팅 후 수동 로그인하면 시작). 자동 로그인·계정·보안 정책은 바꾸지 않는다.
# - LogonType Interactive (기존 두 작업과 동일). RDP 연결 해제·VS Code 종료와 무관하게 세션 안에서 계속 돈다.
# - 이미 실행 중이면 새로 시작하지 않는다 (IgnoreNew + watchdog 자체 잠금).
param([switch]$WhatIf)
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\pythonw.exe'
$script = Join-Path $repo 'automation\watchdog.py'
$action = New-ScheduledTaskAction -Execute $python -Argument "-B `"$script`"" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
if ($WhatIf) { Write-Output "Would register AI-Automation-Watchdog: $python -B `"$script`""; return }
Register-ScheduledTask -TaskName 'AI-Automation-Watchdog' -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Briefing/Shorts watchdog (daemon health, missed briefing catch-up)'
