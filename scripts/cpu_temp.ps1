$out = Join-Path $env:TEMP 'DynamicIsland\cpu_temp.txt'
New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null

while ($true) {
    try {
        $zones = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop
        $max = $null
        foreach ($zone in $zones) {
            $celsius = ($zone.CurrentTemperature / 10.0) - 273.15
            if ($celsius -gt 0 -and ($null -eq $max -or $celsius -gt $max)) {
                $max = $celsius
            }
        }
        if ($null -ne $max) {
            ('{0:N1}' -f $max) | Set-Content -Path $out -Encoding ascii
        }
    } catch {
    }
    Start-Sleep -Seconds 3
}
