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
function Get-DesktopSources([string]$directory) {
    foreach ($item in Get-ChildItem -LiteralPath $directory -Force) {
        if (-not $item.PSIsContainer) { $item }
        elseif ($item.Name -notin @('node_modules','target','dist','gen','.cache','__pycache__')) {
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected linked source directory: $item" }
            Get-DesktopSources $item.FullName
        }
    }
}
function Get-Fingerprint {
    $files = @(Get-DesktopSources $desktop) + @(Get-Item -LiteralPath (Join-Path $root 'setup.bat'))
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $lines = foreach ($file in ($files | Sort-Object FullName)) {
            $relative = $file.FullName.Substring($root.Length).Replace('\','/')
            $digest = $sha.ComputeHash([IO.File]::ReadAllBytes($file.FullName))
            "$relative`0$([BitConverter]::ToString($digest))"
        }
        $bytes = [Text.Encoding]::UTF8.GetBytes(($lines -join "`n"))
        return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '')
    } finally { $sha.Dispose() }
}

Write-Host "NOVA source: $root"
$keys = @('HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*', 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\*', 'HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*')
$webview = Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.name -eq 'Microsoft Edge WebView2 Runtime' -and $_.pv -and $_.pv -ne '0.0.0.0' } | Select-Object -First 1
Report 'WebView2 Runtime' "$($webview.pv)" ([bool]$webview)
if ($Check -or $Prepare) {
    $py = Check-Tool 'py.exe'
    $pyVersion = if ($py) { try { & $py -3.12 --version 2>&1 | Out-String } catch { '' } } else { '' }
    Report 'Python 3.12' ($pyVersion.Trim()) ($LASTEXITCODE -eq 0 -and $pyVersion -match '^Python 3\.12\.')
    $node = Check-Tool 'node.exe'
    $nodeVersion = if ($node) { try { & $node --version 2>&1 | Out-String } catch { '' } } else { '' }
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
    $ollama = Check-Tool 'ollama.exe'
    Report 'Ollama' "$ollama" ([bool]$ollama)
    if ($ollama -and $Check) {
        Write-Host 'Installed model inventory (read-only; requires an already-running Ollama service):'
        # Query only the fixed local endpoint. The CLI can inherit OLLAMA_HOST.
        $response = $null
        try {
            $request = [Net.HttpWebRequest]::Create('http://127.0.0.1:11434/api/tags')
            $request.Proxy = $null
            $request.AllowAutoRedirect = $false
            $request.Timeout = 3000
            $request.ReadWriteTimeout = 3000
            $response = $request.GetResponse()
            if ([int]$response.StatusCode -ne 200) { throw 'Unexpected inventory response' }
            $reader = [IO.StreamReader]::new($response.GetResponseStream())
            try { $inventory = $reader.ReadToEnd() | ConvertFrom-Json }
            finally { $reader.Dispose() }
            foreach ($model in $inventory.models) { Write-Host ($model.name -replace '[^a-zA-Z0-9_./:-]', '?') }
        } catch { Write-Host 'Inventory unavailable; no service or model was started.' }
        finally { if ($response) { $response.Dispose() } }
    }
}
foreach ($lock in @('package-lock.json','src-tauri/Cargo.lock')) {
    if (-not (Test-Path -LiteralPath (Join-Path $desktop $lock) -PathType Leaf)) { throw "Required lockfile missing: $lock" }
}
if ($Check) { if ($missing.Count) { exit 1 }; exit 0 }

$fingerprint = Get-Fingerprint
$cacheValid = (Test-Path -LiteralPath $exe) -and (Test-Path -LiteralPath $stamp) -and (([string](Get-Content -LiteralPath $stamp -Raw)).Trim() -eq $fingerprint)
if (-not $cacheValid) {
    if (-not $Prepare) {
        Write-Host 'No matching cached release. Run setup.bat -Prepare to install locked frontend dependencies and build; this may download packages.'
        exit 1
    }
    if ($missing.Count -gt 0) { Write-Error ("Preparation blocked by missing prerequisites: " + ($missing -join ', ')); exit 1 }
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
