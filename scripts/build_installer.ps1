#requires -Version 5.1
<#
.SYNOPSIS
    Build the GrayDesktopCat PyInstaller app and Inno Setup installer on Windows.

.DESCRIPTION
    Runs scripts\build_windows.bat (unless -SkipAppBuild is given), reads the
    application version from src\main.py, locates the Inno Setup compiler
    (ISCC.exe) and compiles packaging\windows\GrayDesktopCat.iss.

    Output: dist\installer\GrayDesktopCat_Setup.exe

.PARAMETER SkipAppBuild
    Reuse the existing dist\GrayDesktopCat build instead of running PyInstaller.

.PARAMETER Version
    Override the version normally read from APP_VERSION in src\main.py.
#>
[CmdletBinding()]
param(
    [switch]$SkipAppBuild,
    [string]$Version
)

$ErrorActionPreference = "Stop"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

if (-not $SkipAppBuild) {
    Write-Host "[GrayDesktopCat] Building application with PyInstaller..."
    & (Join-Path $PSScriptRoot "build_windows.bat")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }
}

$AppExe = Join-Path $ProjectRoot "dist\GrayDesktopCat\GrayDesktopCat.exe"
if (-not (Test-Path -LiteralPath $AppExe)) {
    throw "PyInstaller output not found: $AppExe (run scripts\build_windows.bat first)"
}

if (-not $Version) {
    $Version = (& python -c "from src.main import APP_VERSION; print(APP_VERSION)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $Version) {
        throw "Could not determine APP_VERSION from src\main.py"
    }
}
if ($Version -notmatch '^\d+(\.\d+){0,3}$') {
    throw "Invalid installer version '$Version' (expected a numeric version such as 1.0.0)"
}

# Locate Inno Setup: PATH first, then an explicit override, then default folders.
$Candidates = New-Object System.Collections.Generic.List[string]
$OnPath = Get-Command "ISCC.exe" -ErrorAction SilentlyContinue
if ($OnPath) { $Candidates.Add($OnPath.Source) }
$SearchDirs = New-Object System.Collections.Generic.List[string]
if ($env:INNO_SETUP_HOME) { $SearchDirs.Add($env:INNO_SETUP_HOME) }
$Pf86 = ${env:ProgramFiles(x86)}
$Pf64 = $env:ProgramFiles
foreach ($Base in @($Pf86, $Pf64)) {
    if ($Base) {
        $SearchDirs.Add((Join-Path $Base "Inno Setup 7"))
        $SearchDirs.Add((Join-Path $Base "Inno Setup 6"))
    }
}
foreach ($Dir in $SearchDirs) {
    $Candidates.Add((Join-Path $Dir "ISCC.exe"))
}
$Iscc = $null
foreach ($Candidate in $Candidates) {
    if ($Candidate -and (Test-Path -LiteralPath $Candidate)) {
        $Iscc = $Candidate
        break
    }
}
if (-not $Iscc) {
    throw "Inno Setup compiler (ISCC.exe) was not found. Install Inno Setup 6.6+ or Inno Setup 7 from https://jrsoftware.org/isdl.php (or set INNO_SETUP_HOME)."
}

$IssFile = Join-Path $ProjectRoot "packaging\windows\GrayDesktopCat.iss"
Write-Host "[GrayDesktopCat] Compiling installer with $Iscc (version $Version)..."
& $Iscc "/DAppVersion=$Version" $IssFile
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE"
}

$SetupExe = Join-Path $ProjectRoot "dist\installer\GrayDesktopCat_Setup.exe"
if (-not (Test-Path -LiteralPath $SetupExe)) {
    throw "Inno Setup finished but the expected installer was not produced: $SetupExe"
}

$SizeMb = [math]::Round((Get-Item -LiteralPath $SetupExe).Length / 1MB, 2)
Write-Host "[GrayDesktopCat] Installer ready: $SetupExe ($SizeMb MB)"
