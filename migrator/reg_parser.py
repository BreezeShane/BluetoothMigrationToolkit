"""
    .Reg file parser class.
"""

from pathlib import Path
import chardet

from .data_classes import (
    BluetoothDevices,
    BluetoothConnection,
    BREDRConnection,
    BLEConnection
)

__all__ = [
    "read_file",
    "parse_bth_devices"
]

def _detect_encoding(_text_file: Path) -> str:
    raw = _text_file.read_bytes()
    result = chardet.detect(raw)
    encoding = result["encoding"]
    return encoding

def _unwrap_reg(_enclosed_str: str) -> str:
    return _enclosed_str[1:-1]

def _is_valid_hex_mac(key: str) -> bool:
    try:
        if len(key) == 12:
            int(key, base=16)
            return True
    except (ValueError, TypeError):
        pass

    return False

def read_file(_file_path: str) -> str:
    """ Read raw file. """
    file_path_obj = Path(_file_path)
    try:
        context = file_path_obj.read_text(encoding="utf-8")
    except IOError as e:
        raise IOError(f"Could not access the file `{_file_path}`.\nMore Details: {e}") from e
    except UnicodeDecodeError:
        file_encoding = _detect_encoding(file_path_obj)
        try:
            context = file_path_obj.read_text(encoding=file_encoding)
        except UnicodeDecodeError as e:
            raise UnicodeDecodeError(
                f"Could not access the file `{_file_path}`.\nMore Details: {e}") from e
    return context

def parse_bth_devices(_reg_context: str, _mapping_context: str) -> BluetoothDevices:
    """ Deserialize reg file. """
    reg_context_lines = [block for block in _reg_context.split("\n\n") if block]
    reg_version, key_root, *device_blocks = reg_context_lines
    del reg_context_lines

    mapping_dict = dict(
        line.split(":", 1) for line in _mapping_context.split("\n")
    )

    key_root = _unwrap_reg(key_root) + "\\"
    local_adapter_mac, connections = parse_bth_connections(key_root, device_blocks, mapping_dict)

    return BluetoothDevices(
        reg_version,
        key_root,
        local_adapter_mac,
        connections
    )

def parse_bth_connections(
        key_root: str,
        _device_blocks: list[str],
        _mapping_dict: dict
    ) -> tuple[str, list[BluetoothConnection]]:
    """ Deserialize texts of device blocks. """
    bredr_block, *ble_blocks = _device_blocks

    local_adapter_mac, bredr_devices = parse_bredr_block(key_root, bredr_block, _mapping_dict)

    local_path = key_root + f"{local_adapter_mac}\\"
    ble_devices = parse_ble_blocks(local_path, ble_blocks, _mapping_dict)

    return local_adapter_mac, bredr_devices + ble_devices
    # connections.extend(parse_single_bth_connection(key_root, bredr_block))
    # for block in ble_blocks:
    #     connections.append(parse_single_bth_connection(key_root, block))

    # return connections

def parse_bredr_block(
        key_root: str,
        bredr_block: str,
        _mapping_dict: dict
    ) -> tuple[str, list[BREDRConnection]]:
    """ Deserialize the text of BR/EDR devices block. """
    key_path, *kv_pairs = bredr_block.splitlines()
    key_path = _unwrap_reg(key_path)
    local_adapter_mac = key_path.removeprefix(key_root)

    bredr_connections = parse_classic_bth_connections(kv_pairs, _mapping_dict)
    return local_adapter_mac, bredr_connections

def parse_ble_blocks(
        key_root: str,
        ble_blocks: str,
        mapping_dict: dict
    ) -> list[BLEConnection]:
    """ Deserialize the text of BLE device blocks. """
    ble_connections: list[BLEConnection] = []
    for block in ble_blocks:
        key_path, *kv_pairs = block.splitlines()
        key_path = _unwrap_reg(key_path)
        mac_addr = key_path.removeprefix(key_root)
        dev_name = mapping_dict[mac_addr]
        ble_connections.append(parse_ble_connection(dev_name, mac_addr, kv_pairs))
    return ble_connections

# def parse_single_bth_connection(
#         key_root: str,
#         _single_block: str
#     ) -> Union[ list[BREDRConnection], BLEConnection ]:
#     """ Deserialize text of single device block. """
#     key_path, *kv_pairs = _single_block.splitlines()
#     key_path = _unwrap_reg(key_path)
#     connection_route = [ mac for mac in key_path.replace(key_root, "").split('\\') if mac ]

#     if len(connection_route) == 1:
#         return parse_classic_bth_connections(kv_pairs)

#     mac_addr = connection_route[-1]
#     return parse_ble_connection(mac_addr, kv_pairs)

def parse_classic_bth_connections(kv_pairs: list[str], mapping_dict: dict) -> list[BREDRConnection]:
    """ Parse classic bluetooth connections. """
    connections: list[BREDRConnection] = []
    for kv_line in kv_pairs:
        key, value = _parse_kv_pair(kv_line)
        if _is_valid_hex_mac(key):
            connections.append(BREDRConnection(
                device_name=mapping_dict[key],
                mac_addr=key,
                link_key=value
            ))
    return connections

def parse_ble_connection(dev_name: str, mac_addr: str, kv_pairs: list[str]) -> BLEConnection:
    """ Parse bluetooth low energy connection. """
    param_dict = {}
    for kv_line in kv_pairs:
        key, value = _parse_kv_pair(kv_line)
        param_dict[key] = value
    return BLEConnection(
        dev_name,
        mac_addr,
        ltk=param_dict["LTK"],
        erand=param_dict["ERand"],
        ediv=param_dict["EDIV"]
    )

def _parse_kv_pair(kv_line: str) -> tuple[str, str]:
    """ Parse text line to a k-v pair. """
    key_wrapped, complex_value = kv_line.split('=')
    key = _unwrap_reg(key_wrapped)
    complex_value = complex_value.split(':')[-1]
    return key, complex_value
