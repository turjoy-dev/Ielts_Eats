<#
.SYNOPSIS
    One-click Windows launcher for IELTS Eats (FastAPI API + Next.js Frontend).
.DESCRIPTION
    Starts the FastAPI backend on http://127.0.0.1:8000 and the Next.js 15 frontend
    on http://127.0.0.1:3000 with pre-flight checks for Python venv, Node modules,
    and already-active ports.
.PARAMETER OpenBrowser
    Automatically open http://127.0.0.1:3000 in the default browser once ready.
.EXAMPLE
    .\start_ielts_eats.ps1
    .\start_ielts_eats.ps1 -OpenBrowser
#>
[CmdletBinding()]
param(
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ApiDir = Join-Path $RootDir "apps\api"
$WebDir = Join-Path $RootDir "apps\web"
$VenvPython = Join-Path $ApiDir ".venv\Scripts\python.exe"
$WebNodeModules = Join-Path $WebDir "node_modules"

function Test-LocalPortListening {
    param([int]$Port)
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $connected = $async.AsyncWaitHandle.WaitOne(250, $false)
        if ($connected) {
            $client.EndConnect($async)
            $client.Close()
            return $true
        }
        $client.Close()
        return $false
    } catch {
        return $false
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  IELTS Eats — Local Production-Hardened Studio Launcher" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

if (-not (Test-Path $VenvPython)) {
    Write-Host "[ERROR] Python virtual environment not found at: $VenvPython" -ForegroundColor Red
    Write-Host "        Run: cd apps\api; python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt" -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $WebNodeModules)) {
    Write-Host "[ERROR] Frontend node_modules not found at: $WebNodeModules" -ForegroundColor Red
    Write-Host "        Run: cd apps\web; npm install" -ForegroundColor Yellow
    exit 1
}

# 1. Start FastAPI Backend (127.0.0.1:8000)
if (Test-LocalPortListening -Port 8000) {
    Write-Host "[OK   ] FastAPI backend is already running on http://127.0.0.1:8000" -ForegroundColor Green
} else {
    Write-Host "[START] Launching FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Yellow
    $apiCmd = "Set-Location '$ApiDir'; & '$VenvPython' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-Command", $apiCmd) -WorkingDirectory $ApiDir | Out-Null
}

# 2. Start Next.js Frontend (127.0.0.1:3000)
if (Test-LocalPortListening -Port 3000) {
    Write-Host "[OK   ] Next.js frontend is already running on http://127.0.0.1:3000" -ForegroundColor Green
} else {
    Write-Host "[START] Launching Next.js frontend on http://127.0.0.1:3000 ..." -ForegroundColor Yellow
    $webCmd = "Set-Location '$WebDir'; npm run dev"
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-Command", $webCmd) -WorkingDirectory $WebDir | Out-Null
}

# 3. Wait briefly for backend health check
$apiReady = $false
for ($i = 0; $i -lt 20; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
        if ($resp.status -eq "ok") {
            $apiReady = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

Write-Host ""
if ($apiReady) {
    Write-Host "[READY] FastAPI Backend : http://127.0.0.1:8000 (Docs: http://127.0.0.1:8000/docs)" -ForegroundColor Green
} else {
    Write-Host "[WAIT ] FastAPI Backend is still initializing on http://127.0.0.1:8000" -ForegroundColor Yellow
}
Write-Host "[READY] IELTS Eats Web  : http://127.0.0.1:3000" -ForegroundColor Green
Write-Host "        Close the two spawned PowerShell windows to stop the servers cleanly." -ForegroundColor Gray
Write-Host ""

if ($OpenBrowser) {
    Start-Process "http://127.0.0.1:3000"
}
