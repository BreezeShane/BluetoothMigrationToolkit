"""
    Bluetooth keys converter.
"""

from .data_classes import (
    BluetoothDevices,
    BREDRConnection,
    BLEConnection
)

__all__ = [
    "transform_bth_connection_credentials"
]

def transform_bth_connection_credentials(bth_devices: BluetoothDevices):
    """ Definition of converting bluetooth keys from Windows"""
    bth_devices.local_adapter_mac = _convert_mac(bth_devices.local_adapter_mac)
    for connection in bth_devices.connections:
        connection.mac_addr = _convert_mac(connection.mac_addr)
        if isinstance(connection, BREDRConnection):
            connection.link_key = _convert_ltk_or_link_key(connection.link_key)
        elif isinstance(connection, BLEConnection):
            connection.ltk = _convert_ltk_or_link_key(connection.ltk)
            connection.erand = _convert_erand(connection.erand)
            connection.ediv = _convert_ediv(connection.ediv)
        else:
            raise TypeError(f"Unknown bluetooth connection type: {type(connection)}.")
    return bth_devices

def _convert_mac(mac_addr_str: str) -> str:
    mac_addr_str = mac_addr_str.upper()
    return ":".join(
        mac_addr_str[i:i+2]
        for i in range(0, len(mac_addr_str), 2)
    )

def _convert_ltk_or_link_key(key: str) -> str:
    return "".join([
        char.upper()
        for char
        in key.split(",")
    ])

def _convert_ediv(ediv_str: str) -> str:
    return int(ediv_str, 16)

def _convert_erand(erand_str: str) -> str:
    rand = "".join(reversed(erand_str.split(",")))
    return int(rand, 16)
