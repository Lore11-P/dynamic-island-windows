#Requires -Version 5.1
<#
Builds the one-folder PyInstaller app and the Inno Setup installer.

Run from anywhere:
  .\packaging\build.ps1                  # app + installer
  .\packaging\build.ps1 -SkipInstaller   # app only
  .\packaging\build.ps1 -SkipBuild       # installer from existing dist
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$VersionFile = Join-Path $Root "dynamic_island\version.py"
$DistApp = Join-Path $Root "dist\DynamicIsland"

$match = Select-String -Path $VersionFile -Pattern '__version__\s*=\s*"([^"]+)"' |
    Select-Object -First 1
if (-not $match) {
    throw "Cannot read __version__ from $VersionFile"
}
$Version = $match.Matches[0].Groups[1].Value
$Setup = Join-Path $Root "dist\DynamicIsland-$Version-setup.exe"

function Write-Step([string]$Text) {
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Invoke-Native([string]$FilePath, [string[]]$Arguments) {
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments `
        -Wait -NoNewWindow -PassThru
    if ($process.ExitCode -ne 0) {
        throw "$FilePath exited with $($process.ExitCode)"
    }
}

Push-Location $Root
try {
    if (-not (Test-Path $Python)) {
        Write-Step "Creating .venv"
        python -m venv $Venv
        if ($LASTEXITCODE -ne 0) { throw "Could not create $Venv" }
        Invoke-Native $Python @("-m", "pip", "install", "--upgrade", "pip")
        Invoke-Native $Python @("-m", "pip", "install", "-r",
                                (Join-Path $Root "requirements.txt"))
    }

    if (-not $SkipBuild) {
        Write-Step "Installing PyInstaller 6.22.3 into .venv (build-time only)"
        Invoke-Native $Python @("-m", "pip", "install", "pyinstaller==6.22.3")

        if (Test-Path $DistApp) {
            Remove-Item $DistApp -Recurse -Force
        }
        Write-Step "Building $DistApp"
        Invoke-Native $Python @(
            "-m", "PyInstaller", "--noconfirm", "--clean",
            "--distpath", (Join-Path $Root "dist"),
            "--workpath", (Join-Path $Root "build"),
            (Join-Path $Root "packaging\dynamic_island.spec")
        )
    }

    if (-not $SkipInstaller) {
        if (-not (Test-Path $DistApp)) {
            throw "Missing $DistApp; run without -SkipBuild first."
        }

        $candidates = @()
        if ($env:LOCALAPPDATA) {
            $candidates += Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
        }
        if (${env:ProgramFiles(x86)}) {
            $candidates += Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"
        }
        if ($env:ProgramFiles) {
            $candidates += Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"
        }
        $Iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
        if (-not $Iscc) {
            $command = Get-Command iscc.exe -ErrorAction SilentlyContinue
            if ($command) { $Iscc = $command.Source }
        }
        if (-not $Iscc) {
            throw "ISCC.exe not found. Install Inno Setup 6 (https://jrsoftware.org/isdl.php) or rerun with -SkipInstaller."
        }

        if (Test-Path $Setup) {
            Remove-Item $Setup -Force
        }
        Write-Step "Building $Setup"
        & $Iscc "/DMyAppVersion=$Version" (Join-Path $Root "packaging\installer.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
        if (-not (Test-Path $Setup)) { throw "Installer not found at $Setup" }
    }

    Write-Step "Done"
    if (-not $SkipBuild) {
        Write-Host "  App folder:  $DistApp"
    }
    if (-not $SkipInstaller) {
        Write-Host "  Installer:   $Setup"
    }
}
finally {
    Pop-Location
}
