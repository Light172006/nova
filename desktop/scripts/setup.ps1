param(
    [switch]$Prepare,
    [switch]$Check
)
$ErrorActionPreference = 'Stop'
# Prevent rustup shims from automatically installing a missing toolchain.
$env:RUSTUP_AUTO_INSTALL = '0'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$desktop = Join-Path $root 'desktop'
$cache = Join-Path $desktop '.cache'
$stamp = Join-Path $cache 'release.sha256'
$exe = Join-Path $desktop 'src-tauri/target/release/nova-desktop.exe'
$missing = [System.Collections.Generic.List[string]]::new()

function Check-Tool([string]$name) {
    $tool = Get-Command $name -ErrorAction SilentlyContinue
    if ($tool) { return $tool.Source }
    return $null
}
function Report([string]$name, [string]$detail, [bool]$ok) {
    if ($ok) { Write-Host "[OK] $name : $detail" }
    else { Write-Host "[MISSING] $name : $detail"; $missing.Add($name) }
}
function Get-Fingerprint {
    $files = @(Get-ChildItem -LiteralPath $desktop -File -Recurse | Where-Object {
        $_.FullName -notmatch '[\\/](node_modules|target|dist|gen|\.cache)[\\/]'
    }) + @(Get-Item -LiteralPath (Join-Path $root 'setup.bat'))
    $lines = foreach ($file in ($files | Sort-Object FullName)) {
        $relative = $file.FullName.Substring($root.Length).Replace('\\','/')
        "$relative`0$((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash)"
    }
    $bytes = [Text.Encoding]::UTF8.GetBytes(($lines -join "`n"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '') }
    finally { $sha.Dispose() }
}

Write-Host "NOVA source: $root"
$py = Check-Tool 'py.exe'
$pyVersion = if ($py) { try { & $py -3.12 --version 2>&1 | Out-String } catch { '' } } else { '' }
Report 'Python 3.12' ($pyVersion.Trim()) ($LASTEXITCODE -eq 0 -and $pyVersion -match '^Python 3\.12\.')
$node = Check-Tool 'node.exe'
$nodeVersion = if ($node) { & $node --version 2>&1 | Out-String } else { '' }
# Supported even-numbered LTS lines; revisit as the Node release schedule changes.
Report 'Node LTS (22, 24, or 26)' ($nodeVersion.Trim()) ($nodeVersion -match '^v(22|24|26)\.')
$npm = Check-Tool 'npm.cmd'
Report 'npm' "$npm" ([bool]$npm)
$rustc = Check-Tool 'rustc.exe'
$rustup = Check-Tool 'rustup.exe'
$rustInfo = if ($rustc) { try { & $rustc -vV 2>&1 | Out-String } catch { '' } } else { '' }
$toolchain = if ($rustup) { try { & $rustup show active-toolchain 2>&1 | Out-String } catch { '' } } else { '' }
Report 'Rust stable MSVC' ($toolchain.Trim()) ($toolchain -match '^stable-' -and $rustInfo -match 'host: .*windows-msvc')
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = if (Test-Path -LiteralPath $vswhere) { & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null } else { '' }
Report 'C++ Build Tools' "$vs" ([bool]$vs)
$kits = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows Kits\Installed Roots' -ErrorAction SilentlyContinue).KitsRoot10
$sdk = if ($kits) { Get-ChildItem (Join-Path $kits 'Include') -Directory -ErrorAction SilentlyContinue | Where-Object { Test-Path (Join-Path $_.FullName 'um/Windows.h') } | Select-Object -Last 1 } else { $null }
Report 'Windows SDK' "$($sdk.FullName)" ([bool]$sdk)
$keys = @('HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\*', 'HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*')
$webview = Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.name -eq 'Microsoft Edge WebView2 Runtime' -and $_.pv -and $_.pv -ne '0.0.0.0' } | Select-Object -First 1
Report 'WebView2 Runtime' "$($webview.pv)" ([bool]$webview)
$ollama = Check-Tool 'ollama.exe'
Report 'Ollama' "$ollama" ([bool]$ollama)
if ($ollama) {
    Write-Host 'Installed model inventory (read-only; requires an already-running Ollama service):'
    try {
        $inventory = & $ollama list 2>&1
        if ($LASTEXITCODE -eq 0) { $inventory | ForEach-Object { Write-Host $_ } }
        else { Write-Host 'Inventory unavailable; no service or model was started.' }
    } catch { Write-Host 'Inventory unavailable; no service or model was started.' }
}
if ($Check) { if ($missing.Count) { exit 1 }; exit 0 }

$fingerprint = Get-Fingerprint
$cacheValid = (Test-Path -LiteralPath $exe) -and (Test-Path -LiteralPath $stamp) -and ((Get-Content -LiteralPath $stamp -Raw).Trim() -eq $fingerprint)
if (-not $cacheValid) {
    if (-not $Prepare) {
        Write-Host 'No matching cached release. Run setup.bat -Prepare to install locked frontend dependencies and build; this may download packages.'
        exit 1
    }
    if ($missing.Count -gt 0) { Write-Error ("Preparation blocked by missing prerequisites: " + ($missing -join ', ')); exit 1 }
    if (-not (Test-Path (Join-Path $desktop 'package-lock.json')) -or -not (Test-Path (Join-Path $desktop 'src-tauri/Cargo.lock'))) { throw 'Lockfiles missing; refusing an unlocked build.' }
    # A failed rebuild may replace the old executable. Never retain its old stamp.
    if (Test-Path -LiteralPath $stamp) { Remove-Item -LiteralPath $stamp -Force }
    Push-Location $desktop
    try {
        Write-Host 'Installing locked frontend dependencies (network may be required)...'
        & $npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'npm ci failed.' }
        Write-Host 'Building release executable without an installer (Cargo may download locked crates)...'
        & $npm run tauri -- build --no-bundle -- --locked
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe)) { throw 'Tauri build failed.' }
        if ((Get-Fingerprint) -ne $fingerprint) { throw 'Sources changed during build; refusing to cache this result.' }
        New-Item -ItemType Directory -Path $cache -Force | Out-Null
        Set-Content -LiteralPath $stamp -Value $fingerprint -Encoding ascii
    } finally { Pop-Location }
}
if (-not $webview) { Write-Error 'WebView2 Runtime is required to launch.'; exit 1 }
Write-Host 'Launching cached release executable.'
Start-Process -FilePath $exe -WorkingDirectory $root | Out-Null
