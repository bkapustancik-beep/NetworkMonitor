#Requires -Version 5.1
<#
.SYNOPSIS
    One-command launcher for Network Monitor app (МІ-2733)
    Creates venv if needed, installs deps, runs the GUI.
#>

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Мережевий монітор - запуск (one command)" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan

$venv = ".venv"
$python = if (Test-Path "$venv\Scripts\python.exe") { "$venv\Scripts\python.exe" } else { "python" }

if (-not (Test-Path "$venv\Scripts\python.exe")) {
    Write-Host "[1/3] Creating virtual environment..." -ForegroundColor Yellow
    & python -m venv $venv
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Failed to create venv. Make sure Python 3.11+ is in PATH."
        exit 1
    }
}

Write-Host "[2/3] Installing dependencies (first run may take 60-120s)..." -ForegroundColor Yellow
& "$venv\Scripts\python.exe" -m pip install -r requirements.txt -q --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {
    Write-Error "pip install failed."
    exit 1
}

Write-Host "[3/3] Launching application..." -ForegroundColor Green
& "$venv\Scripts\python.exe" main.py

Write-Host "`nApplication exited." -ForegroundColor Gray
