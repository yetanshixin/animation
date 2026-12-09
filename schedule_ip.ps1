# 注册计划任务：每 6 小时自动刷新 Cloudflare 优选 IP
# 用法：右键「使用 PowerShell 运行」，或
#   powershell -ExecutionPolicy Bypass -File schedule_ip.ps1

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = (Get-Command py -ErrorAction SilentlyContinue)
if (-not $py) { $py = Get-Command python -ErrorAction SilentlyContinue }
if (-not $py) { Write-Host "找不到 Python，请先安装" -ForegroundColor Red; exit 1 }

$exe    = $py.Source
$script = Join-Path $root "optimize_ip.py"
$task   = "AnimeHub-OptimizeIP"

# 计划任务里没有管理员上下文时写不了 hosts，所以用最高权限运行
$action  = New-ScheduledTaskAction -Execute $exe -Argument "`"$script`" --fast --apply" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
             -RepetitionInterval (New-TimeSpan -Hours 6) `
             -RepetitionDuration ([TimeSpan]::MaxValue)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
              -DontStopIfGoingOnBatteries -StartWhenAvailable `
              -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -Hidden
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
              -LogonType Interactive -RunLevel Highest

Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal `
  -Description "每 6 小时测速 Cloudflare 优选 IP 并写入 hosts（番剧馆加速）" | Out-Null

if ($?) {
    Write-Host "[OK] 已注册计划任务：$task" -ForegroundColor Green
    Write-Host "     每 6 小时自动运行一次，首次将在 2 分钟后执行"
    Write-Host "     立即手动跑一次： schtasks /run /tn $task"
    Write-Host "     删除任务：       schtasks /delete /tn $task /f"
} else {
    Write-Host "[失败] 注册失败，请用管理员身份运行本脚本" -ForegroundColor Red
}
