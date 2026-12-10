param(
  [string]$Adb = "adb.exe",
  [string]$Bundle = "."
)
$ErrorActionPreference = 'Stop'
function Invoke-Adb {
  $result = & $Adb @args
  if ($LASTEXITCODE -ne 0) { throw "ADB command failed: $args" }
  return ($result -join "`n").Trim()
}
$devices = Invoke-Adb devices
$connected = @($devices -split "`n" | Where-Object { $_ -match '^\S+\s+(device|recovery)\s*$' })
if ($connected.Count -ne 1) { throw "Connect exactly one authorized device in TWRP." }
$serial = ($connected[0] -split '\s+')[0]
$model = Invoke-Adb -s $serial shell getprop ro.product.model
$vendor = Invoke-Adb -s $serial shell getprop ro.product.vendor.model
if ($model -ne 'SM-A515F' -and $vendor -ne 'SM-A515F') { throw "Not confirmed SM-A515F: $model / $vendor" }
if ((Invoke-Adb -s $serial shell id -u) -ne '0') { throw "Rooted TWRP shell required." }
$twrp = Invoke-Adb -s $serial shell getprop ro.twrp.version
if (-not $twrp) { throw "TWRP is not confirmed." }
$boot = Invoke-Adb -s $serial shell readlink -f /dev/block/by-name/boot
$darwin = Invoke-Adb -s $serial shell readlink -f /dev/block/by-name/darwin
if ($boot -notmatch '^/dev/block/[A-Za-z0-9._/-]+$' -or $darwin -notmatch '^/dev/block/[A-Za-z0-9._/-]+$' -or $boot -eq $darwin) {
  throw "Missing or ambiguous boot/darwin partition. Never repartition automatically."
}
$bootBytes = [int64](Invoke-Adb -s $serial shell blockdev --getsize64 $boot)
$darwinBytes = [int64](Invoke-Adb -s $serial shell blockdev --getsize64 $darwin)
if ($darwinBytes -lt 8365539328) { throw "Darwin partition too small." }
$manifest = Get-Content -Raw (Join-Path $Bundle 'manifest.json') | ConvertFrom-Json
if ($manifest.model -ne 'SM-A515F') { throw "Incorrect manifest model." }
foreach ($name in @('A51-experimental-boot.img','darwin-system.img')) {
  $file = Join-Path $Bundle $name
  $entry = $manifest.files.PSObject.Properties[$name].Value
  if ((Get-Item $file).Length -ne $entry.bytes -or (Get-FileHash $file -Algorithm SHA256).Hash.ToLowerInvariant() -ne $entry.sha256) { throw "Hash/size mismatch: $name" }
}
if ($manifest.files.'A51-experimental-boot.img'.bytes -gt $bootBytes) { throw "Boot image too large." }
Write-Host "Preflight passed for $model / $serial. boot=$boot ($bootBytes), darwin=$darwin ($darwinBytes)."
Write-Host "READ ONLY. No flash, partition or format operation has been performed."
Write-Host "System contents, GPT identity, backups and physical boot remain to be verified before an installer can be authorized."
