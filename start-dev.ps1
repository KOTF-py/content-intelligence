# start-dev.ps1 - Start the full Content Intelligence dev environment with one command
# Usage: cd csip && .\start-dev.ps1
#
# Starts:
#   1. Postgres (5433) + Redis (6380) via Docker
#   2. Backend (uvicorn :8001) in a new PowerShell window
#   3. Frontend (next dev :3001) in this window
#

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  Content Intelligence by Scabera  " -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path

# ── 1. Infrastructure (Postgres + Redis) ──────────────────────────────
Write-Host "[Infra] Starting Postgres (5433) and Redis (6380) via Docker..." -ForegroundColor Yellow
Set-Location $ScriptDir
docker compose up -d postgres redis
if ($LASTEXITCODE -ne 0) {
    Write-Host "[Infra] ERROR: docker compose failed. Is Docker running?" -ForegroundColor Red
    exit 1
}
Write-Host "[Infra] Postgres and Redis are up." -ForegroundColor Green
Write-Host ""

# ── 2. Backend virtual environment ────────────────────────────────────
$BackendDir = "$ScriptDir\backend"
$VenvDir = "$BackendDir\venv"

if (-not (Test-Path "$VenvDir\Scripts\activate.ps1")) {
    Write-Host "[Backend] Creating Python virtual environment..." -ForegroundColor Yellow
    python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[Backend] ERROR: python -m venv failed. Is Python 3.11+ installed?" -ForegroundColor Red
        exit 1
    }
    Write-Host "[Backend] Installing requirements (first run, may take a minute)..." -ForegroundColor Yellow
    & "$VenvDir\Scripts\pip.exe" install -r "$BackendDir\requirements.txt" --quiet
    Write-Host "[Backend] Dependencies installed." -ForegroundColor Green
} else {
    Write-Host "[Backend] Virtual environment found." -ForegroundColor Green
}
Write-Host ""

# ── 3. Backend (new window) ───────────────────────────────────────────
Write-Host "[Backend] Starting on http://localhost:8001 ..." -ForegroundColor Yellow

# Env vars point at Docker-exposed localhost ports, not internal service names
$BackendEnv = @(
    "`$env:CSIP_DATABASE_URL='postgresql+asyncpg://csip:csip_dev_only@localhost:5433/csip'",
    "`$env:CSIP_REDIS_URL='redis://localhost:6380/0'",
    "`$env:CSIP_EMBEDDING_MODEL='hash'",
    "`$env:CSIP_EMBEDDING_DIMENSION='1024'",
    "`$env:CSIP_DOCS_ENABLED='true'",
    "`$env:CSIP_ALLOW_ANONYMOUS_AUTH='true'",
    "`$env:CSIP_CORS_ORIGINS='http://localhost:3000,http://localhost:3001'",
    "`$env:CSIP_CLERK_AUTHORIZED_PARTIES='http://localhost:3001'",
    "`$env:CSIP_DEBUG='true'"
) -join "; "

Start-Process powershell -ArgumentList @(
    "-NoExit",
    "-Command",
    "Set-Location '$BackendDir'; $BackendEnv; Write-Host 'Activating venv...' -ForegroundColor Green; .\venv\Scripts\activate; Write-Host '' ; Write-Host 'Content Intelligence Backend running on http://localhost:8001' -ForegroundColor Green; Write-Host 'API docs at    http://localhost:8001/docs' -ForegroundColor Green; Write-Host '' ; uvicorn main:app --reload --port 8001"
)

# Give backend a head start before frontend tries to connect
Start-Sleep -Seconds 3

# ── 4. Frontend (this window) ─────────────────────────────────────────
$FrontendDir = "$ScriptDir\frontend"
Write-Host "[Frontend] Starting on http://localhost:3001 ..." -ForegroundColor Yellow
Write-Host ""

Set-Location $FrontendDir

if (-not (Test-Path "node_modules")) {
    Write-Host "[Frontend] Installing npm dependencies (first run)..." -ForegroundColor Yellow
    npm install
    Write-Host ""
}

$env:NEXT_PUBLIC_API_URL = ""
$env:NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY = ""
$env:CSIP_SERVER_API_ORIGIN = "http://localhost:8001"
Write-Host "Content Intelligence Frontend running on http://localhost:3001" -ForegroundColor Green
Write-Host "Backend API at         http://localhost:8001" -ForegroundColor Green
Write-Host "Swagger docs at        http://localhost:8001/docs" -ForegroundColor Green
Write-Host ""
npx next dev -p 3001
