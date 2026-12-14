[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$Project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Project

$Venv = Join-Path $Project '.build-venv'
if (-not (Test-Path (Join-Path $Venv 'Scripts\python.exe'))) {
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3.12 -m venv $Venv
    } else {
        & python.exe -m venv $Venv
    }
}
$Python = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $Python)) { throw "找不到构建 Python：$Python" }

Write-Host '[1/6] 安装依赖到项目本地 .build-venv（不会写入系统 Python）'
& $Python -m pip install --upgrade pip
& $Python -m pip install -r requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }

Write-Host '[2/6] 运行单元测试'
& $Python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw '单元测试失败' }

Write-Host '[3/6] 清理旧构建目录'
Remove-Item -Recurse -Force (Join-Path $Project 'build') -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force (Join-Path $Project 'dist') -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force (Join-Path $Project 'dist\onefile') | Out-Null
New-Item -ItemType Directory -Force (Join-Path $Project 'dist\onedir') | Out-Null

Write-Host '[4/6] 构建单文件版'
& $Python -m PyInstaller --clean --noconfirm --distpath (Join-Path $Project 'dist\onefile') --workpath (Join-Path $Project 'build\onefile') BatteryStrip-onefile.spec
if ($LASTEXITCODE -ne 0) { throw '单文件版构建失败' }

Write-Host '[5/6] 构建 onedir 运行版'
& $Python -m PyInstaller --clean --noconfirm --distpath (Join-Path $Project 'dist\onedir') --workpath (Join-Path $Project 'build\onedir') BatteryStrip-onedir.spec
if ($LASTEXITCODE -ne 0) { throw 'onedir 版构建失败' }

Write-Host '[6/6] 组装交付 ZIP'
$Release = Join-Path $Project 'release'
Remove-Item -Recurse -Force $Release -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $Release | Out-Null
$Docs = @('README.md', '使用说明.md', 'CHANGELOG.md', 'config.default.json')
$OneFileStage = Join-Path $Project 'build\release-onefile'
$OneDirStage = Join-Path $Project 'build\release-onedir'
New-Item -ItemType Directory -Force $OneFileStage | Out-Null
New-Item -ItemType Directory -Force $OneDirStage | Out-Null
Copy-Item (Join-Path $Project 'dist\onefile\BatteryStrip.exe') $OneFileStage
Copy-Item (Join-Path $Project 'dist\onedir\BatteryStrip\*') $OneDirStage -Recurse
foreach ($Doc in $Docs) {
    Copy-Item (Join-Path $Project $Doc) $OneFileStage
    Copy-Item (Join-Path $Project $Doc) $OneDirStage
}
Copy-Item (Join-Path $Project 'config.default.json') (Join-Path $OneFileStage 'config.json')
Copy-Item (Join-Path $Project 'config.default.json') (Join-Path $OneDirStage 'config.json')
Copy-Item (Join-Path $Project 'preview.png') $OneFileStage -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Project 'preview.png') $OneDirStage -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Project 'preview-strip.png') $OneFileStage -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Project 'preview-strip.png') $OneDirStage -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $OneFileStage '*') -DestinationPath (Join-Path $Release 'BatteryStrip-onefile.zip') -Force
Compress-Archive -Path (Join-Path $OneDirStage '*') -DestinationPath (Join-Path $Release 'BatteryStrip-onedir.zip') -Force
Write-Host "构建完成：$Release"
