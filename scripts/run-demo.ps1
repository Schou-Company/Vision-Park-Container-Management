<#
Runs the whole app on this PC for a demo. No Docker, Postgres, Keycloak or Microsoft 365 needed.

  - database: a SQLite file in %LOCALAPPDATA%\visionpark-demo (not in OneDrive)
  - sign-in switched off: you are an admin with every role
  - emails are not sent; they are listed on the System page
  - mailbox intake is off; upload receipt PDFs under Intake instead

Usage (or double-click run-demo.cmd in the project folder):
  .\scripts\run-demo.ps1                 start (creates everything the first time)
  .\scripts\run-demo.ps1 -WithHistory    also import the 5,775 archived containers from the SharePoint CSVs
  .\scripts\run-demo.ps1 -Reset          throw the demo database away and start fresh
  .\scripts\run-demo.ps1 -Port 8001      use another port
Stop with Ctrl+C.
#>
param(
    [switch]$WithHistory,
    [switch]$Reset,
    [switch]$NoBrowser,
    [int]$Port = 8000,
    [string]$CsvDir = "$env:USERPROFILE\Schou Company A S\SC - INTERNT SUPPLY - General\Datafiles\Warehouses\Schou - Vision Park\delivered_containers\sharepoint_containerlist_archive"
)
# "Continue": Windows PowerShell 5.1 would treat normal log output on stderr as an error. Exit codes are checked instead.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$demo = Join-Path $env:LOCALAPPDATA "visionpark-demo"
$venv = Join-Path $demo "venv"
$py = Join-Path $venv "Scripts\python.exe"
$db = Join-Path $demo "demo.db"

if ($Reset -and (Test-Path $db)) { Remove-Item $db -Confirm:$false; Write-Host "Demo database removed." }
New-Item -ItemType Directory -Force $demo | Out-Null

if (-not (Test-Path $py)) {
    Write-Host "First run: creating a Python environment (takes a minute)..."
    python -m venv $venv
    if ($LASTEXITCODE) { throw "Could not create the Python environment. Is Python installed?" }
    & $py -m pip install --quiet --disable-pip-version-check -r (Join-Path $root "requirements.txt")
    if ($LASTEXITCODE) { throw "Installing the requirements failed." }
}

$env:DATABASE_URL = "sqlite:///" + ($db -replace '\\', '/')
$env:DATA_DIR = Join-Path $demo "files"
$env:AUTH_DISABLED = "true"
$env:EMAIL_MODE = "off"
$env:INTAKE_MODE = "off"
$env:LOG_LEVEL = "WARNING"

Push-Location $root
try {
    $isNew = -not (Test-Path $db)
    & $py -m alembic upgrade head *> $null
    if ($LASTEXITCODE) { throw "Database setup failed. Run: $py -m alembic upgrade head   to see why." }
    if ($isNew) {
        & $py -m scripts.seed_demo
        if ($WithHistory) {
            if (Test-Path $CsvDir) {
                Write-Host "Importing the SharePoint archive CSVs..."
                & $py -m scripts.import_legacy --csv-dir $CsvDir
            } else {
                Write-Host "CSV folder not found, skipping history: $CsvDir"
            }
        }
    } elseif ($WithHistory) {
        Write-Host "The demo database already exists; use -Reset -WithHistory to rebuild it with history."
    }
    $url = "http://127.0.0.1:$Port/"
    Write-Host ""
    Write-Host "Vision Park demo running at $url  (Ctrl+C to stop)"
    if (-not $NoBrowser) { Start-Process $url }
    & $py -m uvicorn app.main:app --host 127.0.0.1 --port $Port --log-level warning
} finally {
    Pop-Location
}
