# bridge.ps1 - GSMTC/SMTC -> one compact JSON object per line on stdout.
# Target: Windows PowerShell 5.1 (Desktop). Nothing but JSON is written to stdout.

param([int]$ParentPid = 0)

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'

try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
try { $OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null

# --- Await helper for IAsyncOperation<T> -------------------------------------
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

# --- WinRT types --------------------------------------------------------------
$TManager = $null; $TProps = $null; $TStream = $null
try {
    $TManager = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
    $TProps   = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
    $TStream  = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime]
} catch {
    $err = [ordered]@{ ok = $false; activeId = $null; sessions = @(); error = "WinRT init failed: $($_.Exception.Message)" }
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $err -Compress -Depth 6))
    [Console]::Out.Flush()
    exit 1
}

$StopFile = Join-Path $env:TEMP 'dynamic_island_stop'
$ThumbDir = Join-Path $env:TEMP 'dynamic_island_thumbs'

if (Test-Path -LiteralPath $ThumbDir) {
    try {
        Get-ChildItem -LiteralPath $ThumbDir -Filter '*.png' -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } |
            Remove-Item -Force -ErrorAction SilentlyContinue
    } catch {}
}

# --- Thumbnail -> PNG cache ---------------------------------------------------
function Get-ThumbPath {
    param($Props, [string]$App, [string]$Title, [string]$Artist)
    try {
        $ras = $Props.Thumbnail
        if ($null -eq $ras) { return $null }

        if (-not (Test-Path -LiteralPath $ThumbDir)) {
            New-Item -ItemType Directory -Force -Path $ThumbDir | Out-Null
        }

        $key = "$App$Title$Artist"
        $sha = [System.Security.Cryptography.SHA1]::Create()
        try { $hashBytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($key)) }
        finally { $sha.Dispose() }
        $hex  = -join ($hashBytes | ForEach-Object { $_.ToString('x2') })
        $path = Join-Path $ThumbDir ($hex + '.png')

        if (Test-Path -LiteralPath $path) { return $path }

        $stream = Await ($ras.OpenReadAsync()) $TStream 3000
        if ($null -eq $stream) { return $null }

        # Direct calls cannot bind the WinRT COM object in PowerShell 5.1;
        # reflection lets the CLR marshal it to IInputStream.
        $mi = [System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsStreamForRead' -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IInputStream'
        } | Select-Object -First 1
        if ($null -eq $mi) { return $null }
        $netStream = $mi.Invoke($null, @($stream))
        $tmp = $path + '.tmp'
        try {
            $fs = [System.IO.File]::Create($tmp)
            try { $netStream.CopyTo($fs) } finally { $fs.Dispose() }
            Move-Item -LiteralPath $tmp -Destination $path -Force -ErrorAction Stop | Out-Null
        } catch {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
            return $null
        } finally {
            try { $netStream.Dispose() } catch {}
            try { $stream.Dispose() } catch {}
        }
        return $path
    } catch {
        return $null
    }
}

function ConvertTo-StatusName {
    param($Status)
    switch ([string]$Status) {
        'Playing'  { return 'Playing' }
        'Paused'   { return 'Paused' }
        'Stopped'  { return 'Stopped' }
        'Changing' { return 'Changing' }
        'Closed'   { return 'Closed' }
        default    { return 'Closed' }
    }
}

# --- One session -> ordered dictionary ---------------------------------------
function Get-SessionObject {
    param($Session)

    $app = ''
    try { $app = [string]$Session.SourceAppUserModelId } catch { $app = '' }

    $title = ''; $artist = ''; $album = ''; $thumb = $null
    try {
        $props = Await ($Session.TryGetMediaPropertiesAsync()) $TProps 2500
        if ($null -ne $props) {
            try { $title  = [string]$props.Title }      catch {}
            try { $artist = [string]$props.Artist }     catch {}
            try { $album  = [string]$props.AlbumTitle } catch {}
            try { $thumb  = Get-ThumbPath $props $app $title $artist } catch { $thumb = $null }
        }
    } catch {}

    $status = 'Closed'
    try {
        $pb = $Session.GetPlaybackInfo()
        if ($null -ne $pb) { $status = ConvertTo-StatusName $pb.PlaybackStatus }
    } catch {}

    $positionSec = 0.0; $durationSec = 0.0
    try {
        $tl = $Session.GetTimelineProperties()
        if ($null -ne $tl) {
            $start = $tl.StartTime
            $end   = $tl.EndTime
            $pos   = $tl.Position
            $d = ($end - $start).TotalSeconds
            $p = ($pos - $start).TotalSeconds
            if ($d -gt 0) { $durationSec = [double]([math]::Round($d, 3)) }
            if ($p -gt 0) { $positionSec = [double]([math]::Round($p, 3)) }
        }
    } catch {}

    return [ordered]@{
        id          = $app
        app         = $app
        title       = $title
        artist      = $artist
        album       = $album
        status      = $status
        positionSec = [double]$positionSec
        durationSec = [double]$durationSec
        thumb       = $thumb
    }
}

# --- Ctrl+C: stop cleanly -----------------------------------------------------
$script:stop = $false
try {
    $cancelHandler = [ConsoleCancelEventHandler]{
        param($sender, $e)
        $e.Cancel = $true
        $script:stop = $true
    }
    [Console]::add_CancelKeyPress($cancelHandler)
} catch {}

$script:manager = $null
try { $script:manager = Await ($TManager::RequestAsync()) $TManager 5000 } catch { $script:manager = $null }

try {
    while (-not $script:stop) {
        if (Test-Path -LiteralPath $StopFile) { break }

        if ($ParentPid -gt 0) {
            $alive = $true
            try { $null = [System.Diagnostics.Process]::GetProcessById($ParentPid) }
            catch { $alive = $false }
            if (-not $alive) { break }
        }

        $sessions = @()
        $activeId = $null

        try {
            if ($null -eq $script:manager) {
                try { $script:manager = Await ($TManager::RequestAsync()) $TManager 5000 }
                catch { $script:manager = $null }
            }

            if ($null -ne $script:manager) {
                $raw = $null
                try { $raw = $script:manager.GetSessions() } catch { $raw = $null }

                $firstId = $null
                $playingId = $null
                $playingTitleId = $null
                if ($null -ne $raw) {
                    foreach ($s in @($raw)) {
                        $so = $null
                        try { $so = Get-SessionObject $s } catch { $so = $null }
                        if ($null -ne $so) {
                            $sessions += $so
                            if ([string]::IsNullOrEmpty($firstId)) { $firstId = [string]$so.id }
                            if ($so.status -eq 'Playing') {
                                if ([string]::IsNullOrEmpty($playingId)) { $playingId = [string]$so.id }
                                if (-not [string]::IsNullOrEmpty($so.title) -and
                                    [string]::IsNullOrEmpty($playingTitleId)) {
                                    $playingTitleId = [string]$so.id
                                }
                            }
                        }
                    }
                }

                if (-not [string]::IsNullOrEmpty($playingTitleId)) { $activeId = $playingTitleId }
                elseif (-not [string]::IsNullOrEmpty($playingId)) { $activeId = $playingId }
                elseif (-not [string]::IsNullOrEmpty($firstId)) { $activeId = $firstId }
            }
        } catch {
            $sessions = @()
            $activeId = $null
        }

        $payload = [ordered]@{
            ok       = $true
            activeId = $activeId
            sessions = @($sessions)
        }

        try {
            $json = ConvertTo-Json -InputObject $payload -Compress -Depth 8
            [Console]::Out.WriteLine($json)
            [Console]::Out.Flush()
        } catch {
            [Console]::Out.WriteLine('{"ok":true,"activeId":null,"sessions":[]}')
            [Console]::Out.Flush()
        }

        Start-Sleep -Milliseconds 700
    }
} finally {
    try { [Console]::Out.Flush() } catch {}
}
