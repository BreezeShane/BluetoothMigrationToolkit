# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Parse a Windows ``regedit /e`` export of the BTHPORT pairing keys."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .model import Adapter, BLEConnection, BREDRConnection, Connection

__all__ = ["decode_registry", "parse_registry"]

KEY_ROOT = (
    r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
    r"\services\BTHPORT\Parameters\Keys"
)
_KEY_ROOT_LOWER = KEY_ROOT.lower()
_RAW_ADDRESS = re.compile(r"^[0-9A-Fa-f]{12}$")


@dataclass
class _Section:
    path: str
    values: dict[str, Optional[bytes]]


def decode_registry(data: bytes) -> str:
    """Decode the byte stream produced by ``regedit /e``."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    if len(data) >= 2 and data[1] == 0:
        return data.decode("utf-16-le")
    if len(data) >= 2 and data[0] == 0:
        return data.decode("utf-16-be")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _logical_lines(text: str) -> list[str]:
    """Join physical lines split by the registry format's trailing backslash."""
    lines: list[str] = []
    pending = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if pending:
            line = pending + line
            pending = ""
        if not line or line.startswith(";"):
            continue
        if line.endswith("\\"):
            pending = line[:-1]
            continue
        lines.append(line)
    if pending:
        lines.append(pending)
    return lines


def _read_quoted(line: str, start: int) -> tuple[str, int]:
    chars: list[str] = []
    index = start + 1
    while index < len(line):
        char = line[index]
        if char == "\\" and index + 1 < len(line):
            following = line[index + 1]
            if following in ('"', "\\"):
                chars.append(following)
                index += 2
                continue
        if char == '"':
            return "".join(chars), index + 1
        chars.append(char)
        index += 1
    raise ValueError("Malformed quoted name in Bluetooth registry export.")


def _parse_data(data: str) -> Optional[bytes]:
    data = data.strip()
    if data.startswith('"') or data == "-":
        # String values carry no key material; keep the caller able to detect
        # that a key value had an unexpected type.
        return None
    if data.lower().startswith("dword:"):
        digits = data[6:].strip()
        if not re.fullmatch(r"[0-9A-Fa-f]{1,8}", digits):
            raise ValueError("Malformed dword value in Bluetooth registry export.")
        return int(digits, 16).to_bytes(4, "little")
    match = re.match(r"^hex(?:\([0-9A-Fa-f]+\))?:(.*)$", data, re.IGNORECASE)
    if match:
        body = match.group(1).strip()
        if not body:
            return b""
        octets = [part.strip() for part in body.split(",")]
        if not all(re.fullmatch(r"[0-9A-Fa-f]{2}", octet) for octet in octets):
            raise ValueError("Malformed hex value in Bluetooth registry export.")
        return bytes(int(octet, 16) for octet in octets)
    raise ValueError(f"Unsupported value type in Bluetooth registry export: {data[:16]}")


def _parse_value(line: str) -> tuple[str, Optional[bytes]]:
    if line.startswith("@="):
        name = ""
        data = line[2:]
    elif line.startswith('"'):
        name, end = _read_quoted(line, 0)
        if end >= len(line) or line[end] != "=":
            raise ValueError("Malformed value in Bluetooth registry export.")
        data = line[end + 1 :]
    else:
        raise ValueError("Malformed value in Bluetooth registry export.")
    return name, _parse_data(data)


def _parse_sections(text: str) -> list[_Section]:
    sections: list[_Section] = []
    current: Optional[_Section] = None
    for line in _logical_lines(text):
        if line.startswith("[") and line.endswith("]"):
            current = _Section(path=line[1:-1].strip(), values={})
            sections.append(current)
            continue
        if current is None:
            continue
        name, value = _parse_value(line)
        current.values[name.lower()] = value
    return sections


def _raw_address(value: str) -> Optional[str]:
    if _RAW_ADDRESS.fullmatch(value):
        return value.upper()
    return None


def parse_registry(text: str) -> list[Adapter]:
    """Return every adapter key and its BR/EDR and BLE pairing entries."""
    found_root = False
    adapter_order: list[str] = []
    adapter_values: dict[str, dict[str, Optional[bytes]]] = {}
    seen_adapter_sections: set[str] = set()
    ble_sections: dict[str, list[tuple[str, dict[str, Optional[bytes]]]]] = {}

    for section in _parse_sections(text):
        path_lower = section.path.lower()
        if path_lower == _KEY_ROOT_LOWER:
            found_root = True
            continue
        if not path_lower.startswith(_KEY_ROOT_LOWER + "\\"):
            continue
        found_root = True
        relative = section.path[len(KEY_ROOT) + 1 :]
        parts = relative.split("\\")
        if len(parts) == 1:
            adapter = _raw_address(parts[0])
            if adapter is None:
                continue
            if adapter not in adapter_values:
                adapter_order.append(adapter)
                adapter_values[adapter] = {}
            if adapter in seen_adapter_sections:
                raise ValueError(f"Duplicate Bluetooth adapter section: {adapter}")
            seen_adapter_sections.add(adapter)
            adapter_values[adapter] = section.values
        elif len(parts) == 2:
            adapter = _raw_address(parts[0])
            device = _raw_address(parts[1])
            if adapter is None or device is None:
                continue
            if adapter not in adapter_values:
                adapter_order.append(adapter)
                adapter_values[adapter] = {}
            ble_sections.setdefault(adapter, []).append((device, section.values))

    if not found_root:
        raise ValueError(
            "The registry export does not contain the Windows Bluetooth pairing keys."
        )

    adapters: list[Adapter] = []
    for adapter_address in adapter_order:
        connections: list[Connection] = []
        for value_name, value in adapter_values[adapter_address].items():
            device = _raw_address(value_name)
            if device is None:
                continue
            if value is None:
                raise ValueError(
                    f"Bluetooth link key for {device} has an unexpected registry type."
                )
            connections.append(BREDRConnection(device, value))

        seen_ble: set[str] = set()
        for device, values in ble_sections.get(adapter_address, []):
            if device in seen_ble:
                raise ValueError(f"Duplicate Bluetooth LE entry for {device}")
            seen_ble.add(device)
            names = ("ltk", "erand", "ediv")
            missing = [name.upper() for name in names if name not in values]
            if missing:
                raise ValueError(
                    f"Bluetooth LE entry for {device} is missing {', '.join(missing)}."
                )
            raw = {}
            for name in names:
                value = values[name]
                if value is None:
                    raise ValueError(
                        f"Bluetooth LE field {name.upper()} for {device} "
                        "has an unexpected registry type."
                    )
                raw[name] = value
            connections.append(
                BLEConnection(
                    address=device,
                    ltk=raw["ltk"],
                    erand=raw["erand"],
                    ediv=raw["ediv"],
                )
            )

        adapters.append(Adapter(adapter_address, tuple(connections)))

    return adapters
