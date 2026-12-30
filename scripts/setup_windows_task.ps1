# Đăng ký tác vụ tự động chạy sinh bài Threads mỗi ngày trên Windows Task Scheduler
param(
    [string]$TaskName = "ThreadsAffiliateEngine",
    [string]$RunTime = "06:30"
)

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$UvExe = (Get-Command uv -ErrorAction Stop).Source

$Action = New-ScheduledTaskAction `
    -Execute $UvExe `
    -Argument "run niche-engine run-post" `
    -WorkingDirectory $ProjectDir

$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Chạy multi-agent săn chủ đề + deal và gửi bản nháp Threads về bot Telegram lúc $RunTime" `
    -Force

Write-Host "Đã tạo Windows Scheduled Task '$TaskName' chạy lúc $RunTime mỗi ngày tại $ProjectDir"
