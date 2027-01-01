param([Parameter(Mandatory=$true)][string]$Python, [Parameter(Mandatory=$true)][string]$BasePython)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$exe = (Resolve-Path (Join-Path $root 'desktop/src-tauri/target/release/nova-desktop.exe')).Path
$cache = (Resolve-Path (Join-Path $root 'desktop/.cache')).Path
$report = Join-Path $cache 'd4-result.txt'
'RUNNING' | Set-Content -LiteralPath $report -Encoding UTF8
$fixture = Join-Path $cache ('d4-' + [guid]::NewGuid().ToString('N'))
if (Get-Process nova-desktop -ErrorAction SilentlyContinue) { throw 'Close the existing NOVA desktop before running this fixture.' }
New-Item -ItemType Directory -Path $fixture, (Join-Path $fixture 'desktop/.cache'), (Join-Path $fixture 'source/blobs'), (Join-Path $fixture 'source/manifests/registry.ollama.ai/library/gemma2') -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'nova') -Destination $fixture -Recurse
Copy-Item -LiteralPath (Join-Path $root 'desktop/protocol') -Destination (Join-Path $fixture 'desktop/protocol') -Recurse
Copy-Item -LiteralPath (Join-Path $root 'desktop/worker') -Destination (Join-Path $fixture 'desktop/worker') -Recurse
Copy-Item -LiteralPath (Join-Path $root 'tests/fixtures/owned_ollama_stub.py') -Destination (Join-Path $fixture 'serve')
$bytes = [Text.Encoding]::UTF8.GetBytes('disposable D4 fixture')
$sha = [Security.Cryptography.SHA256]::Create()
try { $digest = ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-','').ToLowerInvariant() } finally { $sha.Dispose() }
[IO.File]::WriteAllBytes((Join-Path $fixture "source/blobs/sha256-$digest"),$bytes)
@{config=@{digest="sha256:$digest"};layers=@()} | ConvertTo-Json -Depth 4 -Compress | Set-Content -LiteralPath (Join-Path $fixture 'source/manifests/registry.ollama.ai/library/gemma2/2b') -Encoding ascii
$primarySid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$expectedSid = ([Security.Principal.NTAccount]::new('JARVIS','Nova')).Translate([Security.Principal.SecurityIdentifier]).Value
$env:NOVA_PYTHON_EXE = $Python
$env:NOVA_OLLAMA_EXE = $BasePython
$env:NOVA_MODEL_SOURCE = Join-Path $fixture 'source'
$env:NOVA_TEST_SCENARIO = 'duplicate'
$hostProcess = $null
$control = $null
try {
    $assembly = Join-Path $fixture 'D4Native.exe'
    Add-Type -Path (Join-Path $PSScriptRoot 'fixtures/D4Native.cs') -OutputAssembly $assembly -OutputType ConsoleApplication
    # Expose only the inert compiled probe. Create the directory with its
    # final ACL so no other account can replace the executable.
    $shared = Join-Path $env:PUBLIC ('NOVA-D4-' + [guid]::NewGuid().ToString('N'))
    $acl = New-Object Security.AccessControl.DirectorySecurity
    $acl.SetSecurityDescriptorSddlForm("O:${primarySid}D:P(A;OICI;FA;;;$primarySid)(A;OICI;FA;;;SY)(A;OICI;FRFX;;;$expectedSid)")
    [void][IO.Directory]::CreateDirectory($shared,$acl)
    $probe = Join-Path $shared 'D4Native.exe'
    [IO.File]::Copy($assembly,$probe)
    $bytes = [IO.File]::ReadAllBytes($assembly)
    [void][Reflection.Assembly]::Load($bytes)
    $hash = [Security.Cryptography.SHA256]::Create()
    try { $release = [BitConverter]::ToString($hash.ComputeHash([IO.File]::ReadAllBytes($exe))).Replace('-','') }
    finally { $hash.Dispose() }
    @("release=$release", "primary_sid=$primarySid", "primary_logon=$([D4Native]::LogonSid())") | Add-Content $report
    $started = Get-Date
    $launcher = Start-Process -FilePath $exe -WorkingDirectory $fixture -PassThru
    if (!$launcher.WaitForExit(5000) -or $launcher.ExitCode -ne 0) { throw 'Expected a successful bootstrap handoff' }
    $hostProcess = Get-Process nova-desktop | Where-Object { $_.Path -eq $exe -and $_.StartTime -ge $started }
    if (@($hostProcess).Count -ne 1) { throw 'Cannot identify private host' }
    # Get-Process does not retain the exit status once the PID disappears.
    # Pin this exact process before checking the owner record and closing it.
    [void]$hostProcess.Handle
    "bootstrap=$($launcher.Id) launch_sd=$([D4Native]::Descriptor($hostProcess.Id,$false))" | Add-Content $report
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    $statusPath = Join-Path $fixture 'desktop/.cache/owned-status.json'
    $protocolPath = Join-Path $fixture 'desktop/.cache/protocol-status'
    do {
        Start-Sleep -Milliseconds 100
        if ($hostProcess.HasExited) { throw 'Fixture host exited during startup.' }
        $ready = (Test-Path -LiteralPath $protocolPath) -and ((Get-Content -LiteralPath $protocolPath -Raw).Trim() -eq 'authenticated ready')
    } until ($ready -or [DateTime]::UtcNow -gt $deadline)
    if (!$ready) { throw 'Fixture host did not become ready.' }
    $status = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
    $mapping = [IO.MemoryMappedFiles.MemoryMappedFile]::OpenExisting("Local\NOVA.Desktop.Owner.$primarySid", [IO.MemoryMappedFiles.MemoryMappedFileRights]::Read)
    try { $view=$mapping.CreateViewAccessor(0,4,[IO.MemoryMappedFiles.MemoryMappedFileAccess]::Read); try { $ownerBefore=$view.ReadInt32(0) } finally { $view.Dispose() } } finally { $mapping.Dispose() }
    if ($ownerBefore -ne $hostProcess.Id) { throw 'Original owner record is inconsistent.' }
    $requestsPath=Join-Path $fixture 'requests'
    $requestsBefore=@(Get-Content -LiteralPath $requestsPath)
    $pidsPath=Join-Path $fixture 'desktop/.cache/owned-pids.txt'
    $jobIds=@(Get-Content $pidsPath | ForEach-Object { [int]$_ })
    if ($jobIds -notcontains $status.worker_pid -or $jobIds -notcontains $status.server_pid) { throw 'Incomplete job evidence' }
    $credential = $Host.UI.PromptForCredential('NOVA D4 test', 'Enter the password for JARVIS\Nova only.', 'JARVIS\Nova', '')
    if ($null -eq $credential -or $credential.UserName -notmatch '^(?i)(JARVIS\\|\.\\)?Nova$') { throw 'Credential prompt cancelled or wrong account selected.' }
    $targets=@()
    foreach ($processId in @($hostProcess.Id)+$jobIds) {
        $proc=Get-Process -Id $processId
        $threads=@($proc.Threads | Sort-Object StartTime)
        if (!$threads.Count) { throw 'Missing process thread' }
        $sample=@($threads[0].Id,$threads[-1].Id | Select-Object -Unique)
        $targets+="p$processId"
        "$($proc.ProcessName) pid=$processId sd=$([D4Native]::Descriptor($processId,$false))" | Add-Content $report
        foreach ($tid in $sample) {
            $targets+="t$tid"
            "pid=$processId tid=$tid sd=$([D4Native]::Descriptor($tid,$true))" | Add-Content $report
        }
    }
    "worker=$($status.worker_pid) server=$($status.server_pid) port=$($status.port)" | Add-Content $report
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $probe
    # Never pass the primary user's environment, checkout or profile to the other token.
    $info.EnvironmentVariables.Clear()
    foreach ($key in @('SystemRoot','WINDIR','ComSpec')) { $info.EnvironmentVariables[$key]=[Environment]::GetEnvironmentVariable($key) }
    $info.EnvironmentVariables['PATH']="$env:SystemRoot\System32;$env:SystemRoot"

    # Compare against an inert process using the pre-fix Windows defaults.
    $control = Start-Process -WindowStyle Hidden -FilePath $BasePython -WorkingDirectory $fixture -ArgumentList '-I -S -c "import time;time.sleep(45)"' -PassThru
    $controlThread=$control.Threads[0].Id
    "control=$($control.Id) sd=$([D4Native]::Descriptor($control.Id,$false))" | Add-Content $report
    "control_tid=$controlThread sd=$([D4Native]::Descriptor($controlThread,$true))" | Add-Content $report
    $info.Arguments = "$primarySid $expectedSid $($targets -join ','),p$($control.Id),t$controlThread"
    $info.UserName = 'Nova'; $info.Domain = 'JARVIS'; $info.Password = $credential.Password
    $info.UseShellExecute = $false; $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true; $info.CreateNoWindow = $true
    $info.WorkingDirectory = Join-Path $env:SystemRoot 'System32'
    try { $alternate = [Diagnostics.Process]::Start($info) }
    finally { $info.Password=$null; $credential.Password.Dispose(); $credential=$null }
    $outputTask=$alternate.StandardOutput.ReadToEndAsync(); $errorTask=$alternate.StandardError.ReadToEndAsync()
    if (!$alternate.WaitForExit(15000)) { $alternate.Kill(); $alternate.WaitForExit(); throw 'Alternate-user fixture timed out.' }
    $stdout=$outputTask.Result; $stderr=$errorTask.Result
    $stdout | Add-Content $report
    if ($stderr -or $alternate.ExitCode -ne 0) { throw "Alternate-user fixture failed. Output: $stdout Error: $stderr" }
    foreach ($required in @('mutex=access_denied','mapping=access_denied','mapping_write=access_denied','primary_forgery=access_denied','alternate_namespace=independent')) {
        if ($stdout -notmatch [regex]::Escape($required)) { throw "Missing alternate-user result: $required. Output: $stdout Error: $stderr" }
    }
    if ($stdout -notmatch [regex]::Escape("alternate_sid=$expectedSid")) { throw 'Alternate process did not run as JARVIS\Nova.' }
    foreach ($target in $targets) {
        if ($stdout -notmatch "(?m)^$target denied=") { throw "Missing probe for $target" }
    }
    if ($hostProcess.HasExited) { throw 'Original host exited during alternate-user checks.' }
    $after = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
    if ($after.server_pid -ne $status.server_pid -or $after.worker_pid -ne $status.worker_pid -or $after.state -ne 'ready') { throw 'Original service changed.' }
    $mapping = [IO.MemoryMappedFiles.MemoryMappedFile]::OpenExisting("Local\NOVA.Desktop.Owner.$primarySid", [IO.MemoryMappedFiles.MemoryMappedFileRights]::Read)
    try { $view=$mapping.CreateViewAccessor(0,4,[IO.MemoryMappedFiles.MemoryMappedFileAccess]::Read); try { $ownerAfter=$view.ReadInt32(0) } finally { $view.Dispose() } } finally { $mapping.Dispose() }
    if ($ownerAfter -ne $ownerBefore) { throw 'Original ownership metadata changed.' }
    $requestsAfter=@(Get-Content -LiteralPath $requestsPath)
    if (Compare-Object $requestsBefore $requestsAfter) { throw 'Unexpected owned-service requests occurred during isolation checks.' }
    if (Compare-Object $jobIds @(Get-Content $pidsPath | ForEach-Object { [int]$_ })) { throw 'Job membership changed' }
    foreach ($processId in $jobIds) { [void](Get-Process -Id $processId) }
    'original_service=unchanged' | Add-Content $report
    if (!$hostProcess.CloseMainWindow()) { throw 'Missing host window' }
    if (!$hostProcess.WaitForExit(15000)) { throw 'Host close timed out' }
    if ($hostProcess.ExitCode -ne 0) { throw "Host exit code $($hostProcess.ExitCode)" }
    $cleanup=Get-Content (Join-Path $fixture 'desktop/.cache/owned-cleanup.json') -Raw | ConvertFrom-Json
    if (!$cleanup.job_empty -or !$cleanup.unloaded -or [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $status.port) { throw 'Incomplete cleanup' }
    'job_empty=true unloaded=true listener=false' | Add-Content $report
    foreach ($target in $targets) {
        if ($stdout -notmatch "(?m)^$target denied=\d+ limited=\[.*?\] dangerous=\[\]\r?$") { throw "Dangerous access or incomplete evidence for $target" }
    }
    'PASS' | Add-Content $report
} catch {
    @('FAIL', $_.Exception.Message) | Add-Content -LiteralPath $report
    throw
} finally {
    if ($control -and !$control.HasExited) { $control.Kill(); $control.WaitForExit() }
    if ($hostProcess -and !$hostProcess.HasExited) { [void]$hostProcess.CloseMainWindow(); if (!$hostProcess.WaitForExit(15000)) { $hostProcess.Kill(); $hostProcess.WaitForExit() } }
    if ($probe -and (Test-Path -LiteralPath $probe)) { Remove-Item -LiteralPath $probe -Force }
    if ($shared -and (Test-Path -LiteralPath $shared)) { [IO.Directory]::Delete($shared) }
    if ($credential) { $credential.Password.Dispose() }
    if ((Resolve-Path -LiteralPath $fixture).Path -eq $fixture -and (Split-Path $fixture) -eq $cache -and (Split-Path $fixture -Leaf) -match '^d4-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $fixture -Recurse -Force
    }
}
