# Keeps the WSL distro (and with it the Aharon bot) running on a Windows PC.
#
# WSL shuts a distro down once no Windows process holds it open, even while
# systemd services like hermes-gateway run inside. This registers a logon task
# that holds it open with `sleep infinity`.
#
# It runs under a headless console: no window at all. A visible window here
# printed nothing, looked like a stray empty terminal, and closing it silently
# let WSL (and the bot) go down.
#
# Run once from Windows PowerShell:  .\windows-keepalive.ps1

$Name   = 'Aharon-WSL-KeepAlive'
$Distro = 'Ubuntu-24.04'

$action   = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\conhost.exe" `
              -Argument "--headless $env:WINDIR\System32\wsl.exe -d $Distro --exec sleep infinity"
$trigger  = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -AllowStartIfOnBatteries `
              -DontStopIfGoingOnBatteries -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

if (Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue) {
  Set-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings | Out-Null
} else {
  Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings | Out-Null
}
Start-ScheduledTask -TaskName $Name
"$Name registered and started (no window)."
