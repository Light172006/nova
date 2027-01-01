param([Parameter(Mandatory=$true)][string]$Exe, [switch]$DenialOnly, [switch]$WaitForFocus)
$ErrorActionPreference = 'Stop'
$Exe = (Resolve-Path -LiteralPath $Exe).Path
Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class NovaInstanceTest {
    public delegate bool Callback(IntPtr hwnd, IntPtr state);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr hwnd, Callback callback, IntPtr state);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr wp, IntPtr lp);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hwnd, int command);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern bool LockSetForegroundWindow(uint code);
    [StructLayout(LayoutKind.Sequential)] struct SECURITY_ATTRIBUTES { public int nLength; public IntPtr descriptor; public int inherit; }
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern bool ConvertStringSecurityDescriptorToSecurityDescriptor(string s, uint revision, out IntPtr descriptor, IntPtr size);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern IntPtr CreateMutex(ref SECURITY_ATTRIBUTES attributes, bool initial, string name);
    [DllImport("kernel32.dll")] static extern void SetLastError(uint value);
    [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr ptr);
    [DllImport("kernel32.dll")] public static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)] static extern IntPtr CreateFileMapping(IntPtr file, ref SECURITY_ATTRIBUTES attributes, uint protect, uint high, uint low, string name);
    [DllImport("kernel32.dll", SetLastError=true)] static extern IntPtr MapViewOfFile(IntPtr mapping, uint access, uint high, uint low, UIntPtr size);
    [DllImport("kernel32.dll", SetLastError=true)] static extern bool UnmapViewOfFile(IntPtr view);
    public static IntPtr CreateValidGlobal(string sid) {
        IntPtr descriptor;
        if (!ConvertStringSecurityDescriptorToSecurityDescriptor("O:" + sid + "D:P(A;;0x001f0001;;;" + sid + ")(A;;0x001f0001;;;SY)", 1, out descriptor, IntPtr.Zero)) throw new System.ComponentModel.Win32Exception();
        try {
            var attrs = new SECURITY_ATTRIBUTES { nLength = Marshal.SizeOf(typeof(SECURITY_ATTRIBUTES)), descriptor = descriptor, inherit = 0 };
            SetLastError(0);
            var handle = CreateMutex(ref attrs, false, "Global\\NOVA.Desktop.Instance." + sid);
            int error = Marshal.GetLastWin32Error();
            if (handle == IntPtr.Zero || error == 183) { if (handle != IntPtr.Zero) CloseHandle(handle); throw new System.ComponentModel.Win32Exception(error); }
            return handle;
        } finally { LocalFree(descriptor); }
    }
    public static IntPtr CreateValidLocal(string sid, int pid) {
        IntPtr descriptor;
        if (!ConvertStringSecurityDescriptorToSecurityDescriptor("O:" + sid + "D:P(A;;0x000f001f;;;" + sid + ")(A;;0x000f001f;;;SY)", 1, out descriptor, IntPtr.Zero)) throw new System.ComponentModel.Win32Exception();
        try {
            var attrs = new SECURITY_ATTRIBUTES { nLength = Marshal.SizeOf(typeof(SECURITY_ATTRIBUTES)), descriptor = descriptor, inherit = 0 };
            SetLastError(0);
            var handle = CreateFileMapping(new IntPtr(-1), ref attrs, 4, 0, 4, "Local\\NOVA.Desktop.Owner." + sid);
            int error = Marshal.GetLastWin32Error();
            if (handle == IntPtr.Zero || error == 183) { if (handle != IntPtr.Zero) CloseHandle(handle); throw new System.ComponentModel.Win32Exception(error); }
            var view = MapViewOfFile(handle, 0x000f001f, 0, 0, new UIntPtr(4));
            if (view == IntPtr.Zero) { CloseHandle(handle); throw new System.ComponentModel.Win32Exception(); }
            Marshal.WriteInt32(view, pid);
            if (!UnmapViewOfFile(view)) { CloseHandle(handle); throw new System.ComponentModel.Win32Exception(); }
            return handle;
        } finally { LocalFree(descriptor); }
    }
}
'@
function Wait-Window($process) {
    for ($i=0; $i -lt 100; $i++) {
        $process.Refresh()
        if ($process.HasExited) { throw "Process $($process.Id) exited before showing a window" }
        if ($process.MainWindowHandle -ne 0) {
            $handle = $process.MainWindowHandle
            Start-Sleep -Seconds 2
            return $handle
        }
        Start-Sleep -Milliseconds 100
    }
    throw "Process $($process.Id) did not show a window"
}
function Window-Text([IntPtr]$window) {
    $parts = [System.Collections.Generic.List[string]]::new()
    [void][NovaInstanceTest]::EnumChildWindows($window, {
        param($handle, $state)
        $text = [Text.StringBuilder]::new(2048)
        if ([NovaInstanceTest]::GetWindowText($handle, $text, $text.Capacity) -gt 0) { $parts.Add($text.ToString()) }
        return $true
    }, [IntPtr]::Zero)
    return $parts -join ' '
}
function Close-Window($process, [IntPtr]$window) {
    [void][NovaInstanceTest]::PostMessage($window, 0x10, [IntPtr]::Zero, [IntPtr]::Zero)
    if (-not $process.WaitForExit(15000)) {
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
        throw "Process $($process.Id) did not close"
    }
}
Add-Type -Path (Join-Path $PSScriptRoot 'fixtures/ReleaseLauncher.cs')
function Start-Nova { [ReleaseLauncher]::Start($Exe, (Split-Path $Exe)) }
if (Get-Process nova-desktop -ErrorAction SilentlyContinue) { throw 'Close existing NOVA instances before running this test.' }

$script:focusDenied = 0
function Test-Activation($second, $window, $label) {
    if (-not $second.WaitForExit(12000)) {
        $second.Refresh()
        if (!$second.MainWindowHandle) { throw 'Duplicate hung without a window' }
        $message = Window-Text $second.MainWindowHandle
        Close-Window $second $second.MainWindowHandle
        if ($message -notmatch 'did not allow it to receive focus' -or $second.ExitCode -eq 0) {
            throw "Unexpected duplicate response: $message"
        }
        $script:focusDenied++
        Write-Output "FAIL $label focus denied, iconic=$([NovaInstanceTest]::IsIconic($window))"
        return
    }
    if ($second.ExitCode -ne 0 -or [NovaInstanceTest]::IsIconic($window) -or [NovaInstanceTest]::GetForegroundWindow() -ne $window) {
        throw "$label did not restore and focus primary"
    }
    Write-Output "PASS $label restore and focus"
}

# Keep a disposable foreground window active during a duplicate launch.
# LSFW_LOCK is scoped to the foreground app. Always unlock before teardown.
if ($DenialOnly) {
    Add-Type -AssemblyName System.Windows.Forms
    $form = New-Object Windows.Forms.Form
    $form.Text = 'NOVA foreground denial fixture'
    $primary = Start-Nova
    try {
        $window = Wait-Window $primary
        $form.Show()
        $form.Activate()
        [Windows.Forms.Application]::DoEvents()
        if ($WaitForFocus) {
            $deadline = [DateTime]::UtcNow.AddSeconds(120)
            while ([NovaInstanceTest]::GetForegroundWindow() -ne $form.Handle -and [DateTime]::UtcNow -lt $deadline) {
                [Windows.Forms.Application]::DoEvents()
                Start-Sleep -Milliseconds 50
            }
        }
        if ([NovaInstanceTest]::GetForegroundWindow() -ne $form.Handle -or
            ![NovaInstanceTest]::LockSetForegroundWindow(1)) { throw 'Fixture could not obtain foreground lock' }
        try {
            $duplicate = Start-Nova
            for ($i = 0; $i -lt 100; $i++) {
                [Windows.Forms.Application]::DoEvents()
                $duplicate.Refresh()
                if ($duplicate.HasExited -or $duplicate.MainWindowHandle -ne [IntPtr]::Zero) { break }
                Start-Sleep -Milliseconds 50
            }
            if ($duplicate.HasExited -or $duplicate.MainWindowHandle -eq [IntPtr]::Zero) { throw 'No denial dialog' }
            $dialog = $duplicate.MainWindowHandle
            $message = Window-Text $dialog
            if ($message -notmatch 'Windows did not allow it to receive focus' -or
                [NovaInstanceTest]::GetForegroundWindow() -eq $window) { throw "Unexpected denial result $message" }
            Write-Output "Observed denial dialog for PID $($duplicate.Id), owner PID $($primary.Id)"
            [void][NovaInstanceTest]::LockSetForegroundWindow(2)
            [void][NovaInstanceTest]::PostMessage($dialog, 0x10, [IntPtr]::Zero, [IntPtr]::Zero)
            for ($i = 0; $i -lt 100 -and !$duplicate.HasExited; $i++) {
                [Windows.Forms.Application]::DoEvents()
                Start-Sleep -Milliseconds 50
            }
            if (!$duplicate.HasExited) { throw 'Denial dialog did not close' }
            $primary.Refresh()
            if ($duplicate.ExitCode -eq 0 -or $primary.HasExited -or $primary.MainWindowHandle -ne $window) {
                throw 'Ownership changed during denial'
            }
            Write-Output 'PASS Windows denied foreground, duplicate explained denial and original owner survived'
        } finally {
            [void][NovaInstanceTest]::LockSetForegroundWindow(2)
            if ($duplicate -and !$duplicate.HasExited -and $duplicate.MainWindowHandle -ne [IntPtr]::Zero) {
                Close-Window $duplicate $duplicate.MainWindowHandle
            }
        }
    } finally {
        $form.Close()
        $form.Dispose()
        if (!$primary.HasExited -and $window) { Close-Window $primary $window }
    }
    exit 0
}

# Same-session restore and focus.
$primary = Start-Nova
try {
    $window = Wait-Window $primary
    [void][NovaInstanceTest]::ShowWindow($window, 6)
    Start-Sleep -Milliseconds 500
    if (-not [NovaInstanceTest]::IsIconic($window)) { throw 'Primary did not minimize' }
    $second = Start-Nova
    Test-Activation $second $window 'same-session'
} finally {
    if (-not $primary.HasExited -and $window) { Close-Window $primary $window }
}

# A byte-identical executable in a different path must find the same owner.
$copyDirectory = Join-Path (Split-Path $PSScriptRoot -Parent) 'desktop\.cache\instance path with spaces'
New-Item -ItemType Directory -Force -Path $copyDirectory | Out-Null
$copy = Join-Path $copyDirectory 'nova-desktop.exe'
Copy-Item -LiteralPath $Exe -Destination $copy -Force
$primary = Start-Nova
try {
    $window = Wait-Window $primary
    [void][NovaInstanceTest]::ShowWindow($window, 6)
    $second = [ReleaseLauncher]::Start($copy, $copyDirectory)
    Test-Activation $second $window 'identical copy in path with spaces'
} finally {
    if ($second -and -not $second.HasExited) {
        $second.Refresh()
        if ($second.MainWindowHandle -ne 0) { [void][NovaInstanceTest]::PostMessage($second.MainWindowHandle, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }
        if (-not $second.WaitForExit(5000)) { Stop-Process -Id $second.Id -Force }
    }
    if (-not $primary.HasExited -and $window) { Close-Window $primary $window }
    Remove-Item -LiteralPath $copy -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $copyDirectory -Force -ErrorAction SilentlyContinue
}

# A different executable image must fail closed rather than target the owner.
New-Item -ItemType Directory -Force -Path $copyDirectory | Out-Null
Copy-Item -LiteralPath $Exe -Destination $copy -Force
$stream = [IO.File]::Open($copy, [IO.FileMode]::Append, [IO.FileAccess]::Write)
try { $stream.Write([byte[]](0x4e,0x4f,0x56,0x41), 0, 4) } finally { $stream.Dispose() }
$primary = Start-Nova
try {
    $window = Wait-Window $primary
    $second = [ReleaseLauncher]::Start($copy, $copyDirectory)
    $dialog = Wait-Window $second
    $message = Window-Text $dialog
    if ($message -notmatch 'executable differs') { throw "Unexpected different-build response: $message" }
    Close-Window $second $dialog
    if ($second.ExitCode -eq 0) { throw 'Different-build duplicate did not fail closed' }
    Write-Output 'PASS different executable image is rejected'
} finally {
    if ($second -and -not $second.HasExited) {
        $second.Refresh()
        if ($second.MainWindowHandle -ne 0) { [void][NovaInstanceTest]::PostMessage($second.MainWindowHandle, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }
        if (-not $second.WaitForExit(5000)) { Stop-Process -Id $second.Id -Force }
    }
    if (-not $primary.HasExited -and $window) { Close-Window $primary $window }
    Remove-Item -LiteralPath $copy -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $copyDirectory -Force -ErrorAction SilentlyContinue
}

# Abrupt termination must release both ownership objects.
$primary = Start-Nova
$window = Wait-Window $primary
Stop-Process -Id $primary.Id -Force
if (-not $primary.WaitForExit(15000)) { throw 'Forced-exit test primary did not exit' }
$recovered = Start-Nova
try {
    $window = Wait-Window $recovered
    Write-Output 'PASS recovery after forced termination'
} finally {
    if (-not $recovered.HasExited -and $window) { Close-Window $recovered $window }
}

# Terminate only test-owned processes at different points during startup.
foreach ($delay in @(0, 100, 500)) {
    $crashing = Start-Nova
    Start-Sleep -Milliseconds $delay
    $crashing.Refresh()
    if (-not $crashing.HasExited) { Stop-Process -Id $crashing.Id -Force }
    if (-not $crashing.WaitForExit(15000)) { throw "Startup termination at $delay ms failed" }
    $recovered = Start-Nova
    try {
        $window = Wait-Window $recovered
        Write-Output "PASS recovery after startup termination at $delay ms"
    } finally {
        if (-not $recovered.HasExited -and $window) { Close-Window $recovered $window }
    }
}

# Race starts: exactly one actual application window may survive. Error dialogs
# are fail-closed secondary processes and are dismissed by this test.
$racing = @()
try {
    1..5 | ForEach-Object { $racing += Start-Nova }
    Start-Sleep -Seconds 12
    $primaryWindows = @()
    $failedClosed = 0
    foreach ($process in $racing) {
        $process.Refresh()
        if ($process.HasExited) { continue }
        if ($process.MainWindowHandle -eq 0) { throw "Race process $($process.Id) has no inspectable window" }
        $class = [Text.StringBuilder]::new(256)
        [void][NovaInstanceTest]::GetClassName($process.MainWindowHandle, $class, $class.Capacity)
        if ($class.ToString() -eq '#32770') {
            $failedClosed++
            Close-Window $process $process.MainWindowHandle
        } else {
            $primaryWindows += [pscustomobject]@{ Process=$process; Window=$process.MainWindowHandle }
        }
    }
    if ($primaryWindows.Count -ne 1) { throw "Expected one primary in start race, found $($primaryWindows.Count)" }
    Write-Output "PASS simultaneous starts: one primary; $failedClosed secondary error dialogs"
} finally {
    foreach ($process in $racing) {
        $process.Refresh()
        if (-not $process.HasExited) {
            if ($process.MainWindowHandle -ne 0) { [void][NovaInstanceTest]::PostMessage($process.MainWindowHandle, 0x10, [IntPtr]::Zero, [IntPtr]::Zero) }
            if (-not $process.WaitForExit(5000)) { Stop-Process -Id $process.Id -Force }
        }
    }
}

# A pre-created object with the wrong DACL must be rejected.
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$created = $false
$squatter = [Threading.Mutex]::new($false, "Global\NOVA.Desktop.Instance.$sid", [ref]$created)
if (-not $created) { $squatter.Dispose(); throw 'Unexpected existing test mutex' }
try {
    $rejected = Start-Nova
    $dialog = Wait-Window $rejected
    $message = Window-Text $dialog
    if ($message -notmatch 'access policy|ownership|security descriptor|instance ownership object') {
        throw "Unexpected pre-created-object response: $message"
    }
    Close-Window $rejected $dialog
    if ($rejected.ExitCode -eq 0) { throw 'Pre-created object was not rejected' }
    Write-Output 'PASS pre-created object with unexpected security is rejected'
} finally { $squatter.Dispose() }

# Simulate a valid global owner with no owner record in this session. This
# exercises the message path; it is not a real cross-session test.
$marker = [NovaInstanceTest]::CreateValidGlobal($sid)
try {
    $secondary = Start-Nova
    $dialog = Wait-Window $secondary
    $message = Window-Text $dialog
    if ($message -notmatch 'another Windows session') { throw "Unexpected absent-local-owner response: $message" }
    Close-Window $secondary $dialog
    if ($secondary.ExitCode -eq 0) { throw 'Absent local owner did not fail closed' }
    Write-Output 'PASS no local owner gives switch-session message (simulated)'
} finally { [void][NovaInstanceTest]::CloseHandle($marker) }

# A pre-created local owner mapping must not be adopted by a new primary.
$mapping = [IO.MemoryMappedFiles.MemoryMappedFile]::CreateNew("Local\NOVA.Desktop.Owner.$sid", 4)
try {
    $rejected = Start-Nova
    $dialog = Wait-Window $rejected
    $message = Window-Text $dialog
    if ($message -notmatch 'owner record already exists|session owner') { throw "Unexpected pre-created owner response: $message" }
    Close-Window $rejected $dialog
    if ($rejected.ExitCode -eq 0) { throw 'Pre-created local owner was not rejected' }
    Write-Output 'PASS pre-created session owner record is rejected'
} finally { $mapping.Dispose() }

# A duplicate must also reject an existing local record with unexpected ACLs.
$marker = [NovaInstanceTest]::CreateValidGlobal($sid)
$mapping = [IO.MemoryMappedFiles.MemoryMappedFile]::CreateNew("Local\NOVA.Desktop.Owner.$sid", 4)
try {
    $rejected = Start-Nova
    $dialog = Wait-Window $rejected
    $message = Window-Text $dialog
    if ($message -notmatch 'access policy|inspect session instance object|ownership') { throw "Unexpected untrusted owner response: $message" }
    Close-Window $rejected $dialog
    if ($rejected.ExitCode -eq 0) { throw 'Untrusted local owner was not rejected' }
    Write-Output 'PASS duplicate rejects session owner with unexpected security'
} finally { $mapping.Dispose(); [void][NovaInstanceTest]::CloseHandle($marker) }

# A correctly protected record pointing to a different program must not be focused.
$marker = [NovaInstanceTest]::CreateValidGlobal($sid)
$mapping = [NovaInstanceTest]::CreateValidLocal($sid, $PID)
try {
    $rejected = Start-Nova
    $dialog = Wait-Window $rejected
    $message = Window-Text $dialog
    if ($message -notmatch 'executable differs') { throw "Unexpected wrong-owner response: $message" }
    Close-Window $rejected $dialog
    if ($rejected.ExitCode -eq 0) { throw 'Wrong owner process was not rejected' }
    Write-Output 'PASS protected owner record pointing at another executable is rejected'
} finally { [void][NovaInstanceTest]::CloseHandle($mapping); [void][NovaInstanceTest]::CloseHandle($marker) }

# A retained process handle makes the stale PID test independent of PID recycling.
$stale = Start-Nova
$staleWindow = Wait-Window $stale
$heldHandle = $stale.Handle
Close-Window $stale $staleWindow
$marker = [NovaInstanceTest]::CreateValidGlobal($sid)
try {
    $mapping = [NovaInstanceTest]::CreateValidLocal($sid, $stale.Id)
    try {
        $rejected = Start-Nova
        $dialog = Wait-Window $rejected
        $message = Window-Text $dialog
        Close-Window $rejected $dialog
        if ($rejected.ExitCode -eq 0 -or $message -notmatch 'owner|exited') {
            throw "Unexpected stale PID response: $message"
        }
        Write-Output 'PASS stale owner PID is rejected'
    } finally { [void][NovaInstanceTest]::CloseHandle($mapping) }
} finally { [void][NovaInstanceTest]::CloseHandle($marker); $stale.Dispose() }

# Removing the squatter must allow a new primary.
$recovered = Start-Nova
try {
    $window = Wait-Window $recovered
    Write-Output 'PASS recovery after pre-created object closes'
} finally {
    if (-not $recovered.HasExited -and $window) { Close-Window $recovered $window }
}

if ($script:focusDenied) { throw "Focus denied in $script:focusDenied case(s)" }
