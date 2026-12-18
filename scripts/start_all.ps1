<#
.SYNOPSIS
    Starts the TNver5 Cloud Monitoring Server (:8000 / Flower gRPC :8080) and all 3 Edge Clients
    (client1 :8001/:9001, client2 :8002/:9002, client3 :8003/:9003).
    Works with both PowerShell 7 (pwsh) and Windows PowerShell 5.1 (powershell).
.PARAMETER Python
    Python 3.13 interpreter to use. Default: .venv\Scripts\python.exe if present, otherwise "python" on PATH.
#>
param(
    [string]$ServerHost = "127.0.0.1",
    [ValidateSet("surgical", "strict_ip_drop")]
    [string]$MitigationMode = "surgical",
    [switch]$StartPostgres,
    [switch]$EnableScapy,
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Shell = if (Get-Command pwsh -ErrorAction SilentlyContinue) { "pwsh" } else { "powershell" }
if (-not $Python) {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $Python = if (Test-Path $VenvPython) { $VenvPython } else { "python" }
}
$PyVersion = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) { throw "Cannot run Python: $Python" }
if ($PyVersion -ne "3.13") {
    Write-Warning "Python $PyVersion detected ($Python). requirements.txt is tested with Python 3.13 only."
}

if ($StartPostgres) {
    Write-Host "[TNver5] Starting PostgreSQL 16 container via Docker Compose..." -ForegroundColor Cyan
    docker compose up -d
    Start-Sleep -Seconds 3
}

Write-Host "[TNver5] Launching Cloud Monitoring & Retraining Server (:8000 | Flower gRPC :8080)..." -ForegroundColor Green
Start-Process $Shell -ArgumentList @(
    "-NoExit", "-Command",
    "Set-Location '$ProjectRoot'; & '$Python' -m server.app"
) -WindowStyle Normal

Start-Sleep -Seconds 3

$Clients = @(
    @{ Id = "client1"; Domain = "smart_home";     Ui = 8001; Gw = 9001 },
    @{ Id = "client2"; Domain = "smart_factory";  Ui = 8002; Gw = 9002 },
    @{ Id = "client3"; Domain = "smart_hospital"; Ui = 8003; Gw = 9003 }
)

$ScapyFlag = if ($EnableScapy) { " --enable-scapy" } else { "" }
foreach ($c in $Clients) {
    Write-Host "[TNver5] Launching $($c.Id) ($($c.Domain)) | UI :$($c.Ui) | Gateway :$($c.Gw)$ScapyFlag..." -ForegroundColor Cyan
    Start-Process $Shell -ArgumentList @(
        "-NoExit", "-Command",
        "Set-Location '$ProjectRoot'; & '$Python' -m edge_client.main --client-id $($c.Id) --server-host $ServerHost --mitigation-mode $MitigationMode$ScapyFlag"
    ) -WindowStyle Normal
    Start-Sleep -Seconds 1
}

Write-Host ""
Write-Host "========================================================================" -ForegroundColor Cyan
Write-Host " TNver5 Cloud & 3 Edge Clients launched!" -ForegroundColor Green
Write-Host "  Cloud Console (7 pages): http://localhost:8000/fleet" -ForegroundColor White
Write-Host "  Model Retraining Studio: http://localhost:8000/retrain" -ForegroundColor Magenta
Write-Host "  M10 XAI Benchmark Lab:   http://localhost:8000/benchmark" -ForegroundColor White
Write-Host "  Edge Read-Only UIs:      :8001 (smart_home), :8002 (smart_factory), :8003 (smart_hospital)" -ForegroundColor White
Write-Host "  IoT Gateways (TCP+UDP):  :9001, :9002, :9003" -ForegroundColor White
Write-Host "  SOC CLI quick wrapper:   .\scripts\socctl.ps1 --help" -ForegroundColor Yellow
Write-Host "========================================================================" -ForegroundColor Cyan
