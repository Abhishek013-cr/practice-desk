# Serve the live demo from this PC: API + worker against the Neon database, exposed through a
# free Cloudflare quick tunnel (public HTTPS URL, no account needed).
#
#   powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1          # start (prints the URL)
#   powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1 -Stop    # stop everything it started
#
# DATABASE_URL comes from a gitignored env file at the repo root: .env.live (or the older name .env.huggingface).
# The URL stays valid while this PC is awake and the processes run; a restart gives a new URL.
param([switch]$Stop, [int]$Port = 8000)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root ".run"
$pidFile = Join-Path $run "pids.txt"
New-Item -ItemType Directory -Force $run | Out-Null

if (Test-Path $pidFile) {
    foreach ($p in Get-Content $pidFile) { try { Stop-Process -Id ([int]$p) -Force -ErrorAction Stop } catch {} }
    Remove-Item $pidFile
}
if ($Stop) { "stopped"; exit 0 }

$envFile = @(".env.live", ".env.huggingface") | ForEach-Object { Join-Path $root $_ } | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $envFile) { throw "create .env.live with one line: DATABASE_URL=postgresql+psycopg://..." }
$line = Get-Content $envFile | Where-Object { $_ -like "DATABASE_URL=*" } | Select-Object -First 1
if (-not $line) { throw "DATABASE_URL= line not found in $envFile" }
$env:DATABASE_URL = $line.Substring("DATABASE_URL=".Length).Trim('"')
$env:FRONTEND_DIST = Join-Path $root "frontend\dist"
$env:WORKER_THREADS = "1"
$env:PYTHONUNBUFFERED = "1"
$py = Join-Path $root ".venv\Scripts\python.exe"
$backend = Join-Path $root "backend"

if (-not (Test-Path (Join-Path $env:FRONTEND_DIST "index.html"))) {
    Push-Location (Join-Path $root "frontend"); npx vite build; Pop-Location
}

$cf = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cf) { $cf = Get-ChildItem "$env:ProgramFiles*\cloudflared\cloudflared.exe", "$env:LOCALAPPDATA\cloudflared\cloudflared.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName }
if (-not $cf) { throw "cloudflared not found: winget install Cloudflare.cloudflared" }

Push-Location $backend
& $py -m alembic upgrade head
Pop-Location

# API and worker share this PC: cap ONNX threads so OCR in the worker cannot starve chat latency.
$env:ONNX_THREADS = "2"
$api = Start-Process $py -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port $Port --proxy-headers" `
    -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput "$run\api.log" -RedirectStandardError "$run\api.err.log"
$env:ONNX_THREADS = [string][Math]::Max(1, [int]([Environment]::ProcessorCount / 2))
$worker = Start-Process $py -ArgumentList "-m app.worker" -WorkingDirectory $backend -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput "$run\worker.log" -RedirectStandardError "$run\worker.err.log"
Remove-Item "$run\tunnel.log" -ErrorAction SilentlyContinue
$tunnel = Start-Process $cf -ArgumentList "tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:$Port --logfile `"$run\tunnel.log`"" `
    -WindowStyle Hidden -PassThru -RedirectStandardError "$run\tunnel.err.log"
@($api.Id, $worker.Id, $tunnel.Id) | Set-Content $pidFile

$url = $null
for ($i = 0; $i -lt 60 -and -not $url; $i++) {
    Start-Sleep 2
    $m = Select-String -Path "$run\tunnel.log", "$run\tunnel.err.log" -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($m) { $url = $m.Matches[0].Value }
}
if (-not $url) { throw "tunnel URL not found; see $run\tunnel.err.log" }
$url | Set-Content "$run\public_url.txt"
for ($i = 0; $i -lt 60; $i++) {
    try { $h = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 5; break } catch { Start-Sleep 2 }
}
"health: $($h | ConvertTo-Json -Compress)"
"LIVE URL: $url"
"logs: $run   stop: scripts\serve_public.ps1 -Stop"
