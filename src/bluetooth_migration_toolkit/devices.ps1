# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

# Collect friendly names for Bluetooth devices, keyed by address.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$names = @{}
$pnpOk = $true
$endpointsOk = $true

function Add-BluetoothName([string]$Address, [string]$Name) {
    if ([string]::IsNullOrWhiteSpace($Address) -or [string]::IsNullOrWhiteSpace($Name)) { return }
    $key = $Address.Replace(':', '').Replace('-', '').ToUpperInvariant()
    if ($key -match '^[0-9A-F]{12}$' -and -not $names.ContainsKey($key)) {
        $names[$key] = $Name.Trim()
    }
}

$prefixes = @(
    'BTHLE\DEV_',
    'BTHENUM\DEV_',
    'BTH\DEV_',
    'BLUETOOTH\DEV_',
    'SWD\BLUETOOTH'
)

try {
    foreach ($device in (Get-PnpDevice -Class Bluetooth -ErrorAction Stop)) {
        $instance = [string]$device.InstanceId
        foreach ($prefix in $prefixes) {
            if ($instance.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                if ($instance -match 'DEV_([0-9A-Fa-f]{12})') {
                    Add-BluetoothName $Matches[1] ([string]$device.FriendlyName)
                }
                break
            }
        }
    }
} catch {
    $pnpOk = $false
}

# Query paired association endpoints using the Windows PowerShell WinRT projection.
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $classicType = [Windows.Devices.Bluetooth.BluetoothDevice, Windows.Devices.Bluetooth, ContentType=WindowsRuntime]
    $leType = [Windows.Devices.Bluetooth.BluetoothLEDevice, Windows.Devices.Bluetooth, ContentType=WindowsRuntime]
    $infoType = [Windows.Devices.Enumeration.DeviceInformation, Windows.Devices.Enumeration, ContentType=WindowsRuntime]
    $collectionType = [Windows.Devices.Enumeration.DeviceInformationCollection, Windows.Devices.Enumeration, ContentType=WindowsRuntime]
    $kind = [Windows.Devices.Enumeration.DeviceInformationKind, Windows.Devices.Enumeration, ContentType=WindowsRuntime]::AssociationEndpoint

    # Windows PowerShell 5.1 cannot call a generic extension method directly.
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Length -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1

    function Wait-BluetoothOperation($Operation, [type]$ResultType) {
        $task = $asTask.MakeGenericMethod($ResultType).Invoke($null, @($Operation))
        $task.GetAwaiter().GetResult()
    }

    $selectors = [ordered]@{
        'BR/EDR' = $classicType::GetDeviceSelectorFromPairingState($true)
        'BLE' = $leType::GetDeviceSelectorFromPairingState($true)
    }
    $addressKey = 'System.Devices.Aep.DeviceAddress'

    foreach ($type in $selectors.Keys) {
        $query = $infoType::FindAllAsync($selectors[$type], [string[]]@($addressKey), $kind)
        foreach ($device in (Wait-BluetoothOperation $query $collectionType)) {
            Add-BluetoothName ([string]$device.Properties[$addressKey]) ([string]$device.Name)
        }
    }
} catch {
    $endpointsOk = $false
}

[pscustomobject]@{
    names = $names
    pnp_ok = $pnpOk
    endpoints_ok = $endpointsOk
} | ConvertTo-Json -Depth 4 -Compress
