# 註冊「台股訊號監控」需要的兩個Windows工作排程器任務。只需要跑一次（或電腦重灌/搬機器時再跑一次）。
# 前提：電腦本身要開機、使用者要登入(沒有用「使用者是否登入都執行」，避免要存密碼)。
$projectRoot = Split-Path -Parent $PSScriptRoot

$action1 = New-ScheduledTaskAction -Execute (Join-Path $projectRoot "run_live.bat") -WorkingDirectory $projectRoot
$trigger1 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:55"
$settings1 = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopOnIdleEnd -ExecutionTimeLimit (New-TimeSpan -Hours 6)
Register-ScheduledTask -TaskName "TWStocks-RunLive" -Action $action1 -Trigger $trigger1 -Settings $settings1 `
    -Description "台股訊號監控：盤中即時5分K迴圈(09:00-13:30)，08:55先啟動留緩衝" -Force

$action2 = New-ScheduledTaskAction -Execute (Join-Path $projectRoot "run_batch.bat") -WorkingDirectory $projectRoot
# 2026-08-25改14:00->15:40：Shioaji模擬帳號的api.daily_quotes()在收盤30分鐘後(14:00)當天
# 資料還沒齊全，回傳空結果，導致run_batch.py每天都誤判成非交易日提早結束、industry_closes
# 停止累積近3週都沒被發現(見run_batch.py class docstring說明)。手動實測15:34呼叫已正常
# 拿到資料，15:40留一點緩衝。
$trigger2 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "15:40"
$settings2 = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "TWStocks-RunBatch" -Action $action2 -Trigger $trigger2 -Settings $settings2 `
    -Description "台股訊號監控：收盤後全市場批次掃描+Telegram通知" -Force

$action3 = New-ScheduledTaskAction -Execute (Join-Path $projectRoot "refresh_daily_data.bat") -WorkingDirectory $projectRoot
$trigger3 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "19:05"
$settings3 = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal3 = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType S4U -RunLevel Limited
Register-ScheduledTask -TaskName "TWStocks-RefreshDailyData" -Action $action3 -Trigger $trigger3 -Settings $settings3 -Principal $principal3 `
    -Description "台股訊號監控：背景檢查並抓取盤後資料(股價/三大法人/估值/月營收/除權息)，取代打開dashboard才抓" -Force

Get-ScheduledTask -TaskName "TWStocks-*" | Select-Object TaskName, State
