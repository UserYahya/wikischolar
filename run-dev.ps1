# Local dev launcher: starts the portable PostgreSQL in .pgsql/.pgdata, then Django runserver.
# Usage:  powershell -ExecutionPolicy Bypass -File .\run-dev.ps1
#         powershell -ExecutionPolicy Bypass -File .\run-dev.ps1 -Lan    (also reachable from a phone on the same Wi-Fi)
param([switch]$Lan)
$root = $PSScriptRoot
$env:DJANGO_DEBUG = "1"
$env:WS_OTP_DEBUG_ECHO = "1"
$env:DJANGO_SSL_REDIRECT = "0"
$env:PYTHONIOENCODING = "utf-8"

$bind = "127.0.0.1:8000"
if ($Lan) {
    # Listen on every network card and accept this PC's own addresses as host names.
    $ips = @(Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        ForEach-Object { $_.IPAddress })
    $env:DJANGO_ALLOWED_HOSTS = (@("localhost", "127.0.0.1") + $ips) -join ","
    $bind = "0.0.0.0:8000"
    foreach ($ip in $ips) { Write-Host "On the phone (same Wi-Fi) open:  http://${ip}:8000/dashboard/" }
}

& "$root\.pgsql\bin\pg_ctl.exe" -D "$root\.pgdata" status *> $null
if ($LASTEXITCODE -ne 0) {
    & "$root\.pgsql\bin\pg_ctl.exe" -D "$root\.pgdata" -l "$root\.pgdata\server.log" -o "-p 5432 -c listen_addresses=localhost" start
}
& "$root\.venv\Scripts\python.exe" "$root\manage.py" runserver $bind
# Stop the database afterwards with:  .\.pgsql\bin\pg_ctl.exe -D .pgdata stop
