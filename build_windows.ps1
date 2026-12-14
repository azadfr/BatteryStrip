[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$Project = $PSScriptRoot
Set-Location -LiteralPath $Project

# Keep all build dependencies inside this project directory.
$Venv = Join-Path $Project '.build-venv'
$Python = Join-Path $Venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python)) {
    if (Test-Path -LiteralPath $Venv) {
        Remove-Item -LiteralPath $Venv -Recurse -Force
    }

    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3.12 -m venv $Venv
    }
    else {
        & python.exe -m venv $Venv
    }

    if ($LASTEXITCODE -ne 0) {
        throw 'Failed to create the local Python virtual environment.'
    }
}

if (-not (Test-Path -LiteralPath $Python)) {
    throw ('Python executable not found: ' + $Python)
}

Write-Host '[1/6] Installing build dependencies into .build-venv'
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw 'Failed to upgrade pip.' }

& $Python -m pip install -r (Join-Path $Project 'requirements-build.txt')
if ($LASTEXITCODE -ne 0) { throw 'Failed to install build dependencies.' }

Write-Host '[2/6] Running unit tests'
& $Python -m unittest discover -s (Join-Path $Project 'tests') -v
if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }

Write-Host '[3/6] Preparing build directories'
$BuildDir = Join-Path $Project 'build'
$DistDir = Join-Path $Project 'dist'
$Release = Join-Path $Project 'release'

foreach ($PathToClean in @($BuildDir, $DistDir, $Release)) {
    if (Test-Path -LiteralPath $PathToClean) {
        Remove-Item -LiteralPath $PathToClean -Recurse -Force
    }
}

$OneFileDist = Join-Path $DistDir 'onefile'
$OneDirDist = Join-Path $DistDir 'onedir'
New-Item -ItemType Directory -Path $OneFileDist -Force | Out-Null
New-Item -ItemType Directory -Path $OneDirDist -Force | Out-Null

Write-Host '[4/6] Building the onefile executable'
& $Python -m PyInstaller --clean --noconfirm `
    --distpath $OneFileDist `
    --workpath (Join-Path $BuildDir 'onefile') `
    (Join-Path $Project 'BatteryStrip-onefile.spec')
if ($LASTEXITCODE -ne 0) { throw 'The onefile PyInstaller build failed.' }

Write-Host '[5/6] Building the onedir executable'
& $Python -m PyInstaller --clean --noconfirm `
    --distpath $OneDirDist `
    --workpath (Join-Path $BuildDir 'onedir') `
    (Join-Path $Project 'BatteryStrip-onedir.spec')
if ($LASTEXITCODE -ne 0) { throw 'The onedir PyInstaller build failed.' }

$OneFileExe = Join-Path $OneFileDist 'BatteryStrip.exe'
$OneDirExe = Join-Path $OneDirDist 'BatteryStrip\BatteryStrip.exe'
if (-not (Test-Path -LiteralPath $OneFileExe)) {
    throw ('Onefile executable was not created: ' + $OneFileExe)
}
if (-not (Test-Path -LiteralPath $OneDirExe)) {
    throw ('Onedir executable was not created: ' + $OneDirExe)
}

Write-Host '[6/6] Packaging release ZIP files'
New-Item -ItemType Directory -Path $Release -Force | Out-Null
$OneFileStage = Join-Path $BuildDir 'release-onefile'
$OneDirStage = Join-Path $BuildDir 'release-onedir'
New-Item -ItemType Directory -Path $OneFileStage -Force | Out-Null
New-Item -ItemType Directory -Path $OneDirStage -Force | Out-Null

Copy-Item -LiteralPath $OneFileExe -Destination $OneFileStage -Force
Copy-Item -Path (Join-Path (Join-Path $OneDirDist 'BatteryStrip') '*') -Destination $OneDirStage -Recurse -Force

$Docs = @('README.md', 'CHANGELOG.md', 'config.default.json')
foreach ($Doc in $Docs) {
    $Source = Join-Path $Project $Doc
    if (-not (Test-Path -LiteralPath $Source)) {
        throw ('Required release file is missing: ' + $Source)
    }
    Copy-Item -LiteralPath $Source -Destination $OneFileStage -Force
    Copy-Item -LiteralPath $Source -Destination $OneDirStage -Force
}

# Include all Markdown guides without embedding non-ASCII file names in this script.
foreach ($DocFile in (Get-ChildItem -LiteralPath $Project -File -Filter '*.md')) {
    Copy-Item -LiteralPath $DocFile.FullName -Destination $OneFileStage -Force
    Copy-Item -LiteralPath $DocFile.FullName -Destination $OneDirStage -Force
}

Copy-Item -LiteralPath (Join-Path $Project 'config.default.json') -Destination (Join-Path $OneFileStage 'config.json') -Force
Copy-Item -LiteralPath (Join-Path $Project 'config.default.json') -Destination (Join-Path $OneDirStage 'config.json') -Force

foreach ($ImageName in @('preview.png', 'preview-strip.png')) {
    $ImagePath = Join-Path $Project $ImageName
    if (Test-Path -LiteralPath $ImagePath) {
        Copy-Item -LiteralPath $ImagePath -Destination $OneFileStage -Force
        Copy-Item -LiteralPath $ImagePath -Destination $OneDirStage -Force
    }
}

Compress-Archive -Path (Join-Path $OneFileStage '*') -DestinationPath (Join-Path $Release 'BatteryStrip-onefile.zip') -Force
if ($LASTEXITCODE -ne 0) { throw 'Failed to create BatteryStrip-onefile.zip.' }

Compress-Archive -Path (Join-Path $OneDirStage '*') -DestinationPath (Join-Path $Release 'BatteryStrip-onedir.zip') -Force
if ($LASTEXITCODE -ne 0) { throw 'Failed to create BatteryStrip-onedir.zip.' }

Write-Host ('[OK] Build complete. Release files are in: ' + $Release)
