<#
.SYNOPSIS
    Installs the Smart Lab Entry Register app and Caddy as Windows services
    with NSSM, so both start on boot and restart after a crash.

.DESCRIPTION
    Creates two services:
      - labregister : python -m uvicorn app.main:app --host 127.0.0.1
                      --port 8000 --workers <Workers>
      - caddy       : caddy run --config C:\labregister\deploy\Caddyfile

    The app reads its own .env from its working directory (pydantic-settings).
    The Caddy service gets LAB_DOMAIN, ALLOWED_NETS and ACME_EMAIL in its
    service environment.  ALLOWED_NETS is taken from the app's .env with
    commas replaced by spaces, because Caddy's remote_ip matcher wants spaces.

    Run from an elevated PowerShell as:
        & .\deploy\install-services.ps1 -AppRoot C:\labregister

.PARAMETER AppRoot
    Where the project was copied, e.g. C:\labregister. Default: C:\labregister.

.PARAMETER NssmPath
    Full path to nssm.exe. Default: C:\nssm\nssm.exe.

.PARAMETER CaddyExe
    Full path to caddy.exe. Default: C:\caddy\caddy.exe.

.PARAMETER Port
    Port uvicorn listens on. Default: 8000.

.PARAMETER Workers
    Number of uvicorn workers (keep at 1-2 on a t3.small). Default: 2.

.PARAMETER RemoveOnly
    Stop and remove both services without reinstalling. No -AppRoot needed.
#>
[CmdletBinding()]
param(
    [string]$AppRoot = "C:\labregister",
    [string]$NssmPath = "C:\nssm\nssm.exe",
    [string]$CaddyExe = "C:\caddy\caddy.exe",
    [int]$Port = 8000,
    [int]$Workers = 2,
    [switch]$RemoveOnly
)

$ErrorActionPreference = "Stop"
$AppService = "labregister"
$CaddyService = "caddy"

function Remove-ServiceIfPresent([string]$Name) {
    if (Get-Service -Name $Name -ErrorAction SilentlyContinue) {
        Write-Host "Stopping and removing existing service '$Name'..."
        Stop-Service -Name $Name -Force -ErrorAction SilentlyContinue
        & $NssmPath remove $Name confirm
        if ($LASTEXITCODE -ne 0) { throw "nssm remove $Name failed (exit $LASTEXITCODE)" }
    }
}

if ($RemoveOnly) {
    Remove-ServiceIfPresent $AppService
    Remove-ServiceIfPresent $CaddyService
    Write-Host "Services removed. (NSSM binaries are left in place.)"
    exit 0
}

if (-not (Test-Path $NssmPath)) { throw "NSSM not found at $NssmPath (download: https://nssm.cc)." }
if (-not (Test-Path $CaddyExe)) { throw "Caddy not found at $CaddyExe (download: https://caddyserver.com/download)." }
if (-not (Test-Path (Join-Path $AppRoot ".env"))) { throw "No .env file found in $AppRoot - create it from deploy\env.example first." }
if (-not (Test-Path (Join-Path $AppRoot ".venv\Scripts\python.exe"))) { throw "Virtual environment not found in $AppRoot\.venv - create it first (python -m venv .venv)." }

$envFile = Get-Content (Join-Path $AppRoot ".env")
$getSetting = {
    param([string]$Key)
    foreach ($line in $envFile) {
        if ($line -match "^\s*$([regex]::Escape($Key))\s*=\s*(.*)$") {
            return $matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return $null
}

$labDomain    = & $getSetting "LAB_DOMAIN"
$allowedComma = & $getSetting "ALLOWED_NETS"
$acmeEmail    = & $getSetting "ACME_EMAIL"
if (-not $labDomain)    { throw "LAB_DOMAIN is not set in $AppRoot\.env" }
if (-not $allowedComma) { throw "ALLOWED_NETS is not set in $AppRoot\.env" }
# Convert the app's comma-separated CIDRs to Caddy's space-separated form.
$allowedSpaces = ($allowedComma -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ }) -join " "

$logDir = Join-Path $AppRoot "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$python = Join-Path $AppRoot ".venv\Scripts\python.exe"
$appParams = "-m uvicorn app.main:app --host 127.0.0.1 --port $Port --workers $Workers"
$caddyfile = Join-Path $AppRoot "deploy\Caddyfile"

# --- Validate the Caddyfile with the same env the service will see ---------- #
$env:LAB_DOMAIN = $labDomain
$env:ALLOWED_NETS = $allowedSpaces
if ($acmeEmail) { $env:ACME_EMAIL = $acmeEmail }
& $CaddyExe validate --config $caddyfile --adapter caddyfile 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) { throw "caddy validate failed (exit $LASTEXITCODE) - fix deploy\Caddyfile or the .env values." }

# --- (Re)create the services ------------------------------------------------ #
Remove-ServiceIfPresent $AppService
Remove-ServiceIfPresent $CaddyService

Write-Host "Installing '$AppService' service..."
& $NssmPath install $AppService $python
& $NssmPath set $AppService AppDirectory $AppRoot
& $NssmPath set $AppService AppParameters $appParams
& $NssmPath set $AppService DisplayName "Smart Lab Entry Register"
& $NssmPath set $AppService Description "FastAPI app for the Smart Lab Entry Register."
& $NssmPath set $AppService Start SERVICE_AUTO_START
& $NssmPath set $AppService AppStdout (Join-Path $logDir "labregister.out.log")
& $NssmPath set $AppService AppStderr (Join-Path $logDir "labregister.err.log")
& $NssmPath set $AppService AppRotateFiles 1
& $NssmPath set $AppService AppRotateBytes 10485760

Write-Host "Installing '$CaddyService' service..."
& $NssmPath install $CaddyService $CaddyExe
& $NssmPath set $CaddyService AppDirectory (Join-Path $AppRoot "deploy")
& $NssmPath set $CaddyService AppParameters "run --config $caddyfile"
& $NssmPath set $CaddyService DisplayName "Caddy web server (Smart Lab Entry)"
& $NssmPath set $CaddyService Description "HTTPS reverse proxy and IP allow-list for the Smart Lab Entry Register."
& $NssmPath set $CaddyService Start SERVICE_AUTO_START
& $NssmPath set $CaddyService AppStdout (Join-Path $logDir "caddy.out.log")
& $NssmPath set $CaddyService AppStderr (Join-Path $logDir "caddy.err.log")
& $NssmPath set $CaddyService AppRotateFiles 1
& $NssmPath set $CaddyService AppRotateBytes 10485760
& $NssmPath set $CaddyService AppEnvironmentExtra "LAB_DOMAIN=$labDomain" "ALLOWED_NETS=$allowedSpaces" "ACME_EMAIL=$acmeEmail"

Write-Host "Starting services..."
Start-Service $AppService
Start-Service $CaddyService

Write-Host ""
Write-Host "Done. Services:"
Get-Service -Name $AppService, $CaddyService | Format-Table -AutoSize
Write-Host "Logs: $logDir"
Write-Host "Site: https://$labDomain/ (HTTPS cert is issued automatically on first request)."