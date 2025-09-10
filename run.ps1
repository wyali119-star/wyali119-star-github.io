# Requires -Version 5.1
# Usage: Right-click > Run with PowerShell, or: powershell -ExecutionPolicy Bypass -File .\run.ps1

$ErrorActionPreference = 'Stop'

function New-Venv {
	param([string]$Path)
	Write-Host "Creating virtual environment..." -ForegroundColor Cyan
	$created = $false
	try {
		if (Get-Command py -ErrorAction SilentlyContinue) {
			py -3 -m venv $Path
			$created = $true
		}
	} catch {}
	if (-not $created) {
		try {
			python -m venv $Path
			$created = $true
		} catch {}
	}
	if (-not $created) {
		Write-Host "Falling back to virtualenv..." -ForegroundColor Yellow
		try { pip install virtualenv | Out-Null } catch {}
		python -m virtualenv $Path
	}
}

function Ensure-Pip {
	try { python -m pip --version | Out-Null; return $true } catch {}
	try {
		Write-Host "Bootstrapping pip via ensurepip..." -ForegroundColor Yellow
		python -m ensurepip --upgrade
		python -m pip --version | Out-Null
		return $true
	} catch {
		return $false
	}
}

# Move to script directory
Set-Location -Path $PSScriptRoot

Write-Host "[1/6] Checking .env file..." -ForegroundColor Cyan
if (-not (Test-Path ".env")) {
	if (Test-Path "env.example") {
		Copy-Item -Path "env.example" -Destination ".env"
		Write-Host ".env created from env.example" -ForegroundColor Green
		Write-Host "Opening .env in Notepad. Please edit SECRET_KEY and (optionally) DATABASE_URL, then save and close." -ForegroundColor Yellow
		Start-Process notepad ".env"
	} else {
		"SECRET_KEY=change-me" | Out-File -Encoding utf8 ".env"
		Write-Host ".env created with default SECRET_KEY. Edit it later." -ForegroundColor Yellow
	}
}

if (-not (Get-Command python -ErrorAction SilentlyContinue) -and -not (Get-Command py -ErrorAction SilentlyContinue)) {
	Write-Host "Python not found. Please install Python 3.10+ and re-run." -ForegroundColor Red
	exit 1
}

$useGlobal = $false

Write-Host "[2/6] Creating virtual environment (if missing)..." -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
	try { New-Venv -Path ".venv" } catch { $useGlobal = $true }
}

$activate = Join-Path ".venv" "Scripts/Activate.ps1"
if (-not (Test-Path $activate)) { $useGlobal = $true }

if (-not $useGlobal) {
	Write-Host "[3/6] Activating virtual environment..." -ForegroundColor Cyan
	try { . $activate } catch { $useGlobal = $true }
}

if (-not $useGlobal) {
	Write-Host "[4/6] Ensuring pip is available..." -ForegroundColor Cyan
	if (-not (Ensure-Pip)) { $useGlobal = $true }
}

if ($useGlobal) {
	Write-Host "Virtualenv unavailable. Using system Python." -ForegroundColor Yellow
	Write-Host "[4/6] Installing dependencies (user-site)..." -ForegroundColor Cyan
	if (Get-Command py -ErrorAction SilentlyContinue) {
		py -3 -m pip install --user --upgrade pip
		py -3 -m pip install --user -r requirements.txt
	} else {
		python -m pip install --user --upgrade pip
		python -m pip install --user -r requirements.txt
	}
	Write-Host "[5/6] Starting app with system Python..." -ForegroundColor Cyan
	$env:FLASK_APP = "app.py"
	if (Get-Command py -ErrorAction SilentlyContinue) { py -3 app.py } else { python app.py }
	exit 0
}

Write-Host "[5/6] Installing dependencies..." -ForegroundColor Cyan
python -m pip install --upgrade pip
pip install -r requirements.txt

Write-Host "[6/6] Starting app..." -ForegroundColor Cyan
$env:FLASK_APP = "app.py"
python app.py
