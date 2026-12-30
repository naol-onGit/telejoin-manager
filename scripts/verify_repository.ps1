<#
.SYNOPSIS
    Verifies the TeleJoin Manager repository setup without installing anything.

.DESCRIPTION
    Milestone 1 verification:
      - required root files, documentation, and directory placeholders exist;
      - Git is initialized and files are tracked;
      - Python, Node.js, and npm match the pinned toolchain;
      - secrets, sessions, databases, dependencies, and build outputs are ignored;
      - important source and configuration files are not ignored.

.EXAMPLE
    .\scripts\verify_repository.ps1
#>

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$script:Failures = 0

function Add-Check {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][bool]$Passed,
        [string]$Detail = ''
    )

    if ($Passed) {
        Write-Host ("[PASS] {0}" -f $Name) -ForegroundColor Green
    }
    else {
        $suffix = ''
        if ($Detail) {
            $suffix = ' - ' + $Detail
        }
        Write-Host ("[FAIL] {0}{1}" -f $Name, $suffix) -ForegroundColor Red
        $script:Failures++
    }
}

function Get-ToolOutput {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [string[]]$Arguments = @()
    )

    try {
        $output = (& $Exe @Arguments 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -ne 0) {
            return $null
        }
        return $output
    }
    catch {
        return $null
    }
}

function Get-VersionFromOutput {
    param([string]$Text)

    if (-not $Text) {
        return $null
    }

    if ($Text -match '(\d+\.\d+\.\d+)') {
        return $Matches[1]
    }

    return $null
}

Write-Host ''
Write-Host 'TeleJoin Manager - repository verification' -ForegroundColor Cyan
Write-Host ("Repository: {0}" -f $repoRoot)
Write-Host ''

# ---------------------------------------------------------------------------
# Required files and directories
# ---------------------------------------------------------------------------

$requiredFiles = @(
    '.editorconfig',
    '.gitattributes',
    '.gitignore',
    '.nvmrc',
    '.python-version',
    'README.md',
    'package.json',
    'docs\architecture.md',
    'docs\development.md',
    'docs\security.md',
    'docs\qa.md',
    'docs\decisions\0001-local-first-desktop-architecture.md',
    'electron-builder.yml',
    'backend\telejoin-backend.spec',
    'backend\requirements-build.txt',
    'installer\icons\app.ico',
    'installer\nsis\installer.nsh',
    'scripts\build_release.ps1',
    'scripts\generate_icon.py',
    'scripts\verify_packaged.py',
    'scripts\verify_repository.ps1'
)

foreach ($file in $requiredFiles) {
    $fullPath = Join-Path $repoRoot $file
    Add-Check ("File exists: {0}" -f $file) (Test-Path -LiteralPath $fullPath -PathType Leaf)
}

$requiredDirectories = @(
    'electron\ipc',
    'electron\backend',
    'frontend\src\components',
    'frontend\src\pages',
    'frontend\src\hooks',
    'frontend\src\services',
    'frontend\src\types',
    'frontend\src\utils',
    'backend\app\api',
    'backend\app\telegram',
    'backend\app\services',
    'backend\app\models',
    'backend\app\schemas',
    'backend\app\workers',
    'backend\tests',
    'backend\migrations',
    'installer\icons',
    'installer\nsis'
)

foreach ($directory in $requiredDirectories) {
    $fullPath = Join-Path $repoRoot $directory
    $exists = Test-Path -LiteralPath $fullPath -PathType Container
    $hasFiles = $false
    if ($exists) {
        $firstEntry = Get-ChildItem -LiteralPath $fullPath -Force -File -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        $hasFiles = $null -ne $firstEntry
    }
    Add-Check ("Directory exists and is populated: {0}" -f $directory) ($exists -and $hasFiles)
}

# ---------------------------------------------------------------------------
# Toolchain pins
# ---------------------------------------------------------------------------

$pythonExpected = (Get-Content -LiteralPath (Join-Path $repoRoot '.python-version') -Raw).Trim()
$nodeExpected = (Get-Content -LiteralPath (Join-Path $repoRoot '.nvmrc') -Raw).Trim()
$npmExpected = $null

Add-Check ("Python pin file is {0}" -f $pythonExpected) ($pythonExpected -match '^\d+\.\d+\.\d+$')
Add-Check ("Node pin file is {0}" -f $nodeExpected) ($nodeExpected -match '^\d+\.\d+\.\d+$')

try {
    $packageJson = Get-Content -LiteralPath (Join-Path $repoRoot 'package.json') -Raw | ConvertFrom-Json
    Add-Check 'package.json is valid JSON' ($null -ne $packageJson)
    if ($packageJson.packageManager -and ($packageJson.packageManager -match '^npm@(\d+\.\d+\.\d+)$')) {
        $npmExpected = $Matches[1]
    }
}
catch {
    Add-Check 'package.json is valid JSON' $false $_.Exception.Message
}

$gitOutput = Get-ToolOutput -Exe 'git' -Arguments @('--version')
$gitVersion = Get-VersionFromOutput -Text $gitOutput
Add-Check ("Git is available (found {0})" -f $(if ($gitVersion) { $gitVersion } else { 'nothing' })) ($null -ne $gitVersion)

$pythonOutput = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonOutput = Get-ToolOutput -Exe 'py' -Arguments @('-3.14', '--version')
}
if (-not $pythonOutput) {
    $pythonOutput = Get-ToolOutput -Exe 'python' -Arguments @('--version')
}
$pythonActual = Get-VersionFromOutput -Text $pythonOutput
Add-Check ("Python {0}" -f $pythonExpected) ($pythonActual -eq $pythonExpected) ("found {0}" -f $(if ($pythonActual) { $pythonActual } else { 'nothing' }))

$nodeOutput = Get-ToolOutput -Exe 'node' -Arguments @('--version')
$nodeActual = Get-VersionFromOutput -Text $nodeOutput
Add-Check ("Node.js {0}" -f $nodeExpected) ($nodeActual -eq $nodeExpected) ("found {0}" -f $(if ($nodeActual) { $nodeActual } else { 'nothing' }))

$npmOutput = Get-ToolOutput -Exe 'npm' -Arguments @('--version')
$npmActual = Get-VersionFromOutput -Text $npmOutput
Add-Check ("npm {0}" -f $npmExpected) ($null -ne $npmExpected -and $npmActual -eq $npmExpected) ("found {0}" -f $(if ($npmActual) { $npmActual } else { 'nothing' }))

# ---------------------------------------------------------------------------
# Git repository state
# ---------------------------------------------------------------------------

$gitDirectory = Join-Path $repoRoot '.git'
Add-Check 'Git repository is initialized' (Test-Path -LiteralPath $gitDirectory -PathType Container)

$insideWorkTree = Get-ToolOutput -Exe 'git' -Arguments @('-C', $repoRoot, 'rev-parse', '--is-inside-work-tree')
Add-Check 'Git recognizes the working tree' ($insideWorkTree -eq 'true')

$trackedFiles = @()
if ($insideWorkTree -eq 'true') {
    $trackedFiles = @(& git -C $repoRoot ls-files 2>$null)
}
Add-Check ("Repository tracks files (tracked: {0})" -f $trackedFiles.Count) ($trackedFiles.Count -gt 0)

# ---------------------------------------------------------------------------
# Ignore rules for secrets, runtime data, dependencies, and outputs
# ---------------------------------------------------------------------------

$mustBeIgnored = @(
    '.env',
    'config/secrets.dpapi',
    'certs/private.key',
    'database/telejoin.db',
    'sessions/telegram.session',
    'sessions/telegram.session.enc',
    'node_modules/electron/index.js',
    'frontend/dist/index.html',
    'backend/build/telejoin-backend.exe',
    'backend/dist/telejoin-backend.exe',
    'backend/.devdata/telejoin.db',
    'release/TeleJoin-Manager-Setup.exe'
)

foreach ($path in $mustBeIgnored) {
    & git -C $repoRoot check-ignore -q --no-index -- $path 2>$null
    Add-Check ("Ignored: {0}" -f $path) ($LASTEXITCODE -eq 0)
}

$mustNotBeIgnored = @(
    'README.md',
    'package.json',
    'docs/architecture.md',
    'backend/telejoin-backend.spec',
    'backend/requirements-build.txt',
    'electron-builder.yml',
    'scripts/build_release.ps1',
    'scripts/generate_icon.py',
    'scripts/verify_packaged.py',
    'installer/icons/app.ico',
    'installer/nsis/installer.nsh'
)

foreach ($path in $mustNotBeIgnored) {
    & git -C $repoRoot check-ignore -q --no-index -- $path 2>$null
    Add-Check ("Not ignored: {0}" -f $path) ($LASTEXITCODE -ne 0)
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

Write-Host ''
if ($script:Failures -eq 0) {
    Write-Host 'Repository verification passed.' -ForegroundColor Green
    exit 0
}

Write-Host ("Repository verification failed ({0} check(s))." -f $script:Failures) -ForegroundColor Red
exit 1
