# bluetooth_bridge.ps1 - paired Bluetooth devices and connection state as JSON lines.
# Target: Windows PowerShell 5.1 (Desktop). Nothing but JSON is written to stdout.

param([int]$ParentPid = 0)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}
try { $OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch {}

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

$TDI = $null; $TCol = $null; $TBT = $null; $TRadio = $null; $TRadioList = $null
try {
    $TDI = [Windows.Devices.Enumeration.DeviceInformation, Windows.Devices.Enumeration, ContentType=WindowsRuntime]
    $TCol = [Windows.Devices.Enumeration.DeviceInformationCollection, Windows.Devices.Enumeration, ContentType=WindowsRuntime]
    $TBT = [Windows.Devices.Bluetooth.BluetoothDevice, Windows.Devices.Bluetooth, ContentType=WindowsRuntime]
    $TRadio = [Windows.Devices.Radios.Radio, Windows.Devices.Radios, ContentType=WindowsRuntime]
    $TRadioList = [System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]
} catch {
    [Console]::Out.WriteLine('{"ok":true,"radio":"Unknown","devices":[]}')
    [Console]::Out.Flush()
    exit 1
}

$StopFile = Join-Path $env:TEMP 'dynamic_island_bt_stop'

function Get-RadioState {
    try {
        $radios = Await ($TRadio::GetRadiosAsync()) $TRadioList 3000
        foreach ($r in $radios) {
            if ([string]$r.Kind -eq 'Bluetooth') { return [string]$r.State }
        }
    } catch {}
    return 'Unknown'
}

function Get-FriendlyName {
    param([string]$Address, [string]$Fallback)
    if (-not [string]::IsNullOrEmpty($Address)) {
        try {
            $lower = $Address.ToLowerInvariant()
            $bytes = (Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices\$lower" -Name Name -ErrorAction Stop).Name
            if ($null -ne $bytes -and $bytes.Length -gt 0) {
                $text = [System.Text.Encoding]::UTF8.GetString($bytes).Trim([char]0).Trim()
                if (-not [string]::IsNullOrWhiteSpace($text)) { return $text }
            }
        } catch {}
        try {
            $base = "HKLM:\SYSTEM\CurrentControlSet\Enum\BTHENUM\Dev_$Address"
            foreach ($child in @(Get-ChildItem -Path $base -ErrorAction SilentlyContinue)) {
                try {
                    $value = (Get-ItemProperty -Path $child.PSPath -Name FriendlyName -ErrorAction Stop).FriendlyName
                    if (-not [string]::IsNullOrWhiteSpace($value)) { return [string]$value }
                } catch {}
            }
        } catch {}
    }
    return $Fallback
}

function Get-Category {
    param([string]$Name)
    $n = ([string]$Name).ToLowerInvariant()
    if ($n -match 'headset|headphone|audio|cuffie|auricolare|airpod|buds|speaker|sound') { return 'Audio' }
    if ($n -match 'controller|gamepad|joy') { return 'Controller' }
    if ($n -match 'keyboard|tastiera') { return 'Keyboard' }
    if ($n -match 'mouse|trackpad') { return 'Mouse' }
    if ($n -match 'phone|iphone|android') { return 'Phone' }
    return 'Bluetooth'
}

function Get-Devices {
    $out = @()
    try {
        $selector = $TBT::GetDeviceSelectorFromPairingState($true)
        $found = Await ($TDI::FindAllAsync($selector)) $TCol 5000
        foreach ($d in @($found)) {
            try {
                $bt = Await ($TBT::FromIdAsync($d.Id)) $TBT 3000
                if ($null -eq $bt) { continue }
                $address = ''
                try { $address = ('{0:X12}' -f [uint64]$bt.BluetoothAddress) } catch {}
                $name = [string]$bt.Name
                $name = Get-FriendlyName $address $name
                if ([string]::IsNullOrWhiteSpace($name)) { continue }
                $status = [string]$bt.ConnectionStatus
                $out += [ordered]@{
                    id        = [string]$d.Id
                    address   = $address
                    name      = $name
                    connected = ($status -eq 'Connected')
                    paired    = $true
                    status    = $status
                    category  = (Get-Category $name)
                }
            } catch {}
        }
    } catch {}
    $out = @($out | Sort-Object -Property @{Expression={ if ($_.connected) { 0 } else { 1 } }}, @{Expression={ $_.name.ToLowerInvariant() }})
    return $out
}

try {
    while ($true) {
        if (Test-Path -LiteralPath $StopFile) { break }
        if ($ParentPid -gt 0) {
            try { $null = [System.Diagnostics.Process]::GetProcessById($ParentPid) }
            catch { break }
        }

        $payload = [ordered]@{
            ok      = $true
            radio   = (Get-RadioState)
            devices = @(Get-Devices)
        }
        try {
            $json = ConvertTo-Json -InputObject $payload -Compress -Depth 6
            [Console]::Out.WriteLine($json)
            [Console]::Out.Flush()
        } catch {
            [Console]::Out.WriteLine('{"ok":true,"radio":"Unknown","devices":[]}')
            [Console]::Out.Flush()
        }
        Start-Sleep -Milliseconds 2000
    }
} finally {
    try { [Console]::Out.Flush() } catch {}
}
