# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Convert parsed pairing entries to Schema v1 connection records."""

from __future__ import annotations

import re
from typing import Mapping, Optional, Union

from .model import Adapter, BLEConnection, BREDRConnection, Connection

__all__ = ["convert_adapters", "format_address"]

_ADDRESS_DIGITS = re.compile(r"^[0-9A-Fa-f]{12}$")
_KEY_BYTES = 16
_ERAND_BYTES = 8
_EDIV_MAX = 0xFFFF


def format_address(value: str) -> str:
    """Return an address as uppercase colon-separated octets."""
    if not isinstance(value, str):
        raise ValueError("Invalid Bluetooth address.")
    digits = value.replace(":", "").replace("-", "")
    if not _ADDRESS_DIGITS.fullmatch(digits):
        raise ValueError(f"Invalid Bluetooth address: {value!r}")
    digits = digits.upper()
    return ":".join(digits[index : index + 2] for index in range(0, 12, 2))


def _name(value: object) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid Bluetooth device name.")
    value = value.strip()
    return value or None


def _values(connection: Connection) -> dict:
    if isinstance(connection, BREDRConnection):
        if len(connection.link_key) != _KEY_BYTES:
            raise ValueError(
                f"Bluetooth link key for {connection.address} is not 16 bytes."
            )
        return {"link_key": connection.link_key.hex().upper()}
    if isinstance(connection, BLEConnection):
        if len(connection.ltk) != _KEY_BYTES:
            raise ValueError(
                f"Bluetooth LTK for {connection.address} is not 16 bytes."
            )
        if len(connection.erand) != _ERAND_BYTES:
            raise ValueError(
                f"Bluetooth ERand for {connection.address} is not 8 bytes."
            )
        ediv = int.from_bytes(connection.ediv, "little")
        if ediv > _EDIV_MAX:
            raise ValueError(f"Bluetooth EDIV for {connection.address} exceeds 16 bits.")
        return {
            "ltk": connection.ltk.hex().upper(),
            "erand": int.from_bytes(connection.erand, "little"),
            "ediv": ediv,
        }
    raise TypeError(f"Unsupported Bluetooth connection record: {type(connection)}")


def convert_adapters(
    adapters: list[Adapter], names: Optional[Mapping[str, str]] = None
) -> list[dict]:
    """Build the Schema v1 ``adapters`` array from parsed and collected data."""
    name_by_address: dict[str, Optional[str]] = {}
    for address, name in (names or {}).items():
        name_by_address[format_address(address)] = _name(name)

    result: list[dict] = []
    for adapter in adapters:
        connections: list[dict] = []
        for connection in adapter.connections:
            address = format_address(connection.address)
            if isinstance(connection, BREDRConnection):
                connection_type = "BR/EDR"
            elif isinstance(connection, BLEConnection):
                connection_type = "BLE"
            else:
                raise TypeError(
                    f"Unsupported Bluetooth connection record: {type(connection)}"
                )
            connections.append(
                {
                    "name": name_by_address.get(address),
                    "address": address,
                    "type": connection_type,
                    "values": _values(connection),
                }
            )
        result.append(
            {
                "address": format_address(adapter.address),
                "connections": connections,
            }
        )
    return result
