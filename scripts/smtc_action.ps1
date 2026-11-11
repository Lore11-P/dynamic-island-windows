# action.ps1 - act on the current GSMTC/SMTC session.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File action.ps1 playpause|next|previous|play|pause|stop
# Prints {"ok":true} or {"ok":false,"error":"..."} to stdout and exits 0/1.

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null

$script:AsTaskGeneric = $null
try {
    $script:AsTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and
        $_.GetGenericArguments().Count -eq 1 -and
        $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1)
} catch { $script:AsTaskGeneric = $null }

function Await {
    param($Operation, [Type]$ResultType, [int]$TimeoutMs = -1)
    if ($null -eq $Operation) { throw 'Null async operation' }
    if ($null -eq $script:AsTaskGeneric) { throw 'WindowsRuntime AsTask helper unavailable' }
    $m = $script:AsTaskGeneric.MakeGenericMethod($ResultType)
    $task = $m.Invoke($null, @($Operation))
    if ($TimeoutMs -lt 0) {
        if (-not $task.Wait(-1)) { throw 'Async wait returned false' }
    } else {
        if (-not $task.Wait($TimeoutMs)) { throw "Async timeout after $TimeoutMs ms" }
    }
    return $task.Result
}

function Write-Result {
    param([bool]$Ok, [string]$ErrorText)
    if ($Ok) { $obj = [ordered]@{ ok = $true } }
    else     { $obj = [ordered]@{ ok = $false; error = $ErrorText } }
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $obj -Compress -Depth 4))
    [Console]::Out.Flush()
}

$action = ''
if ($args.Count -ge 1) { $action = [string]$args[0] }

$methodMap = @{
    'playpause' = 'TryTogglePlayPauseAsync'
    'next'      = 'TrySkipNextAsync'
    'previous'  = 'TrySkipPreviousAsync'
    'play'      = 'TryPlayAsync'
    'pause'     = 'TryPauseAsync'
    'stop'      = 'TryStopAsync'
}

if (-not $methodMap.ContainsKey($action)) {
    Write-Result $false "Unknown action '$action'. Use playpause|next|previous|play|pause|stop."
    exit 1
}

try {
    $TManager = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
    $manager = Await ($TManager::RequestAsync()) $TManager 5000
} catch {
    Write-Result $false "WinRT init/request failed: $($_.Exception.Message)"
    exit 1
}

if ($null -eq $manager) {
    Write-Result $false 'No session manager available.'
    exit 1
}

$chosen = $null
$first  = $null
try {
    $raw = $manager.GetSessions()
    foreach ($s in @($raw)) {
        if ($null -eq $first) { $first = $s }
        try {
            $pb = $s.GetPlaybackInfo()
            if ($null -ne $pb -and [string]$pb.PlaybackStatus -eq 'Playing') { $chosen = $s; break }
        } catch {}
    }
} catch {
    Write-Result $false "Enumerating sessions failed: $($_.Exception.Message)"
    exit 1
}
if ($null -eq $chosen) { $chosen = $first }

if ($null -eq $chosen) {
    Write-Result $false 'No active media session.'
    exit 1
}

$method = $methodMap[$action]
try {
    $result = [bool](Await ($chosen.$method()) ([bool]) 4000)
} catch {
    Write-Result $false "Action '$action' failed: $($_.Exception.Message)"
    exit 1
}

if ($result) {
    Write-Result $true
    exit 0
} else {
    Write-Result $false "Session rejected action '$action' (method returned false)."
    exit 1
}
