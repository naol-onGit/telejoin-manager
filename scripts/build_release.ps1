<#
.SYNOPSIS
    Builds the TeleJoin Manager Windows release installer.

.DESCRIPTION
    Steps:
      1. Compile Electron main/preload and the React renderer (npm run build).
      2. Bundle the Python backend with PyInstaller (one-directory, onedir).
      3. Package the app and backend with electron-builder + NSIS.
      4. Write release\TeleJoin-Manager-Setup.exe.sha256.

    Outputs:
      backend\build\dist\telejoin-backend\telejoin-backend.exe
      release\TeleJoin-Manager-Setup.exe
      release\TeleJoin-Manager-Setup.exe.sha256

    Requires the pinned backend virtual environment (with
    backend\requirements-build.txt installed) and npm dependencies.
#>

[CmdletBinding()]
param(
    [switch]$SkipTypecheck
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

function Invoke-Step {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][scriptblock]$Action
    )
    Write-Host ""
    Write-Host "==> $Name"
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "$Name failed with exit code $LASTEXITCODE"
    }
}

$python = Join-Path $repoRoot 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "Backend virtual environment not found at $python. Create it and install backend\requirements-dev.txt and backend\requirements-build.txt."
}

if (-not (Test-Path (Join-Path $repoRoot 'node_modules\electron-builder'))) {
    throw "node_modules is missing electron-builder. Run npm install first."
}

if (-not $SkipTypecheck) {
    Invoke-Step 'TypeScript typecheck' { npm run typecheck }
}

Invoke-Step 'Build Electron main/preload and renderer' { npm run build }

Invoke-Step 'Bundle backend with PyInstaller' { npm run build:backend }

$backendExe = Join-Path $repoRoot 'backend\build\dist\telejoin-backend\telejoin-backend.exe'
if (-not (Test-Path $backendExe)) {
    throw "PyInstaller did not produce $backendExe"
}
Write-Host "Backend bundle: $backendExe"

Invoke-Step 'Package Windows installer with electron-builder (NSIS)' {
    & (Join-Path $repoRoot 'node_modules\.bin\electron-builder.cmd') --win nsis --x64 --publish never
}

$installer = Join-Path $repoRoot 'release\TeleJoin-Manager-Setup.exe'
if (-not (Test-Path $installer)) {
    throw "electron-builder did not produce $installer"
}

$hash = (Get-FileHash -Path $installer -Algorithm SHA256).Hash.ToLowerInvariant()
$checksumPath = "$installer.sha256"
$checksumLine = "$hash  TeleJoin-Manager-Setup.exe"
[System.IO.File]::WriteAllText($checksumPath, "$checksumLine`n", (New-Object System.Text.UTF8Encoding($false)))

$sizeMb = [Math]::Round((Get-Item $installer).Length / 1MB, 2)
Write-Host ""
Write-Host "Release installer: $installer ($sizeMb MB)"
Write-Host "SHA-256: $hash"
Write-Host "Checksum file: $checksumPath"
