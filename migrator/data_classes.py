"""
    Dataclass definitions.
"""
# from enum import StrEnum
from dataclasses import dataclass, is_dataclass, fields

__all__ = [
    "BluetoothDevices",
    "BluetoothConnection",
    "BREDRConnection",
    "BLEConnection",
    # "BluetoothConnectionType"
]

# class BluetoothConnectionType(StrEnum):
#     """ Enumeration of bluetooth connection type. """
#     BREDR = "BR/EDR"
#     BLE = "BLE"


@dataclass
class BluetoothConnection:
    """ Base class for Bluetooth connection parameters. """
    device_name: str
    mac_addr: str
    # connection_type: str


@dataclass
class BREDRConnection(BluetoothConnection):
    """ Classic Bluetooth (BR/EDR) connection parameters. """
    link_key: str
    # connection_type: BluetoothConnectionType = BluetoothConnectionType.BREDR


@dataclass
class BLEConnection(BluetoothConnection):
    """ Bluetooth Low Energy connection parameters. """
    ltk: str
    erand: str
    ediv: str
    # connection_type: BluetoothConnectionType = BluetoothConnectionType.BLE


@dataclass
class BluetoothDevices:
    """Windows Bluetooth registry export data"""
    reg_version: str
    key_root: str
    local_adapter_mac: str
    connections: list[BluetoothConnection]

    def __str__(self):
        return _structured_format(self)


def _structured_format(obj, indent: int = 0) -> str:
    """ Pretty output the parser. """
    pad = "  " * indent
    lines = []

    if is_dataclass(obj):
        cls_name = obj.__class__.__name__
        lines.append(f"{pad}{cls_name}")

        for f in fields(obj):
            field_name = f.name
            field_value = getattr(obj, field_name)

            if isinstance(field_value, list):
                lines.append(f"{pad}  {field_name}:")
                for item in field_value:
                    item_str = _structured_format(item, indent + 2)
                    lines.append(item_str)
            else:
                value_str = _structured_format(field_value, indent + 1).lstrip()
                lines.append(f"{pad}  {field_name}: {value_str}")
    else:
        lines.append(f"{pad}{obj!r}")
    return "\n".join(lines)
