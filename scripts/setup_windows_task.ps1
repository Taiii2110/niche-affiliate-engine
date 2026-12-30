# Đăng ký tác vụ tự động chạy lúc 06:30 sáng hằng ngày trên Windows Task Scheduler
param(
    [string]$TaskName = "NicheAffiliateMorningDigest",
    [string]$RunTime = "06:30"
)

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$UvExe = (Get-Command uv -ErrorAction Stop).Source

$Action = New-ScheduledTaskAction `
    -Execute $UvExe `
    -Argument "run niche-engine run-morning" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Chạy multi-agent săn tin + lọc deal và gửi bản nháp về Telegram lúc $RunTime" `
    -Force

Write-Host "✅ Đã tạo Windows Scheduled Task '$TaskName' chạy lúc $RunTime mỗi ngày tại $ProjectDir"
