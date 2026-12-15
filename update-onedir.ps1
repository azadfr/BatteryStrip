[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Target)
$ErrorActionPreference = 'Stop'
$Target = (Resolve-Path -LiteralPath $Target).Path
$Internal = Join-Path $Target '_internal'
$OldExe = Join-Path $Target 'BatteryStrip.exe'
$NewExe = Join-Path $PSScriptRoot 'BatteryStrip.exe'
if (-not (Test-Path -LiteralPath $OldExe -PathType Leaf) -or -not (Test-Path -LiteralPath $Internal -PathType Container)) {
    throw 'Target must be the existing onedir folder containing BatteryStrip.exe and _internal.'
}
if ((Resolve-Path -LiteralPath $OldExe).Path -eq (Resolve-Path -LiteralPath $NewExe).Path) { throw 'Extract the update to a separate folder first.' }
if (Get-Process -Name BatteryStrip -ErrorAction SilentlyContinue) { throw 'Exit all BatteryStrip processes first.' }
$Manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw | ConvertFrom-Json
if ((Get-FileHash -LiteralPath $NewExe -Algorithm SHA256).Hash -ne $Manifest.exe_sha256) { throw 'New EXE checksum mismatch.' }
$Expected = @{}
foreach ($Property in $Manifest.internal.PSObject.Properties) { $Expected[$Property.Name] = $Property.Value }
$Files = @(Get-ChildItem -LiteralPath $Internal -File -Recurse -Force)
if ($Expected.Count -eq 0 -or $Files.Count -ne $Expected.Count) { throw 'Dependency list differs. No files changed. Download full onedir package.' }
foreach ($File in $Files) {
    $Relative = $File.FullName.Substring($Internal.Length + 1).Replace('\','/')
    if (-not $Expected.ContainsKey($Relative) -or (Get-FileHash -LiteralPath $File.FullName -Algorithm SHA256).Hash -ne $Expected[$Relative]) {
        throw ('Dependency mismatch: ' + $Relative + '. No files changed. Download full onedir package.')
    }
}
# Do not touch config.json, last_devices.json or _internal. Keep a rollback EXE.
$Backup = $OldExe + '.bak-' + (Get-Date -Format 'yyyyMMdd-HHmmssfff')
Copy-Item -LiteralPath $OldExe -Destination $Backup
try { Copy-Item -LiteralPath $NewExe -Destination $OldExe -Force }
catch { Copy-Item -LiteralPath $Backup -Destination $OldExe -Force; throw }
Write-Host 'Update complete. Existing settings and dependencies preserved.'
