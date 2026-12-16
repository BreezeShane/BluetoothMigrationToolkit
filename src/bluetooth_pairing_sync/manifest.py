# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read and validate the merged Schema v1 Bluetooth manifest."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional


_ADDRESS = re.compile(r"^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$")
_KEY = re.compile(r"^[0-9A-F]{32}$")


class ManifestError(ValueError):
    """The manifest is not a valid Schema v1 document."""


@dataclass(frozen=True)
class Connection:
    name: Optional[str]
    address: str
    type: str
    values: dict[str, Any] = field(repr=False)


@dataclass(frozen=True)
class Adapter:
    address: str
    connections: tuple[Connection, ...]


def normalize_name(value: str) -> str:
    """Return the comparison form used for cross-system device names."""
    return unicodedata.normalize("NFC", value.strip()).casefold()


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError("Duplicate JSON property.")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ManifestError(f"Invalid JSON numeric constant: {value}.")


def _require_object(value: Any, keys: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ManifestError(f"{path} must be an object.")
    actual = set(value)
    missing = keys - actual
    extra = actual - keys
    if missing:
        raise ManifestError(f"{path} is missing: {', '.join(sorted(missing))}.")
    if extra:
        raise ManifestError(f"{path} has unsupported properties.")
    return value


def _address(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _ADDRESS.fullmatch(value):
        raise ManifestError(f"{path} must be an uppercase, colon-separated MAC address.")
    return value


def _validate_key(value: Any, path: str) -> None:
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise ManifestError(f"{path} must be 32 uppercase hexadecimal digits.")


def _parse_connection(value: Any, path: str) -> Connection:
    item = _require_object(value, {"name", "address", "type", "values"}, path)
    name = item["name"]
    if name is not None and (not isinstance(name, str) or not name):
        raise ManifestError(f"{path}.name must be a non-empty string or null.")
    address = _address(item["address"], f"{path}.address")
    kind = item["type"]
    if kind not in ("BLE", "BR/EDR"):
        raise ManifestError(f"{path}.type must be 'BLE' or 'BR/EDR'.")

    if kind == "BLE":
        values = _require_object(
            item["values"], {"ltk", "erand", "ediv"}, f"{path}.values"
        )
        _validate_key(values["ltk"], f"{path}.values.ltk")
        for field, maximum in (("erand", 0xFFFFFFFFFFFFFFFF), ("ediv", 0xFFFF)):
            number = values[field]
            if type(number) is not int or not 0 <= number <= maximum:
                raise ManifestError(
                    f"{path}.values.{field} must be an integer from 0 to {maximum}."
                )
    else:
        values = _require_object(item["values"], {"link_key"}, f"{path}.values")
        _validate_key(values["link_key"], f"{path}.values.link_key")

    return Connection(name, address, kind, values)


def parse_manifest(document: Any) -> tuple[Adapter, ...]:
    """Validate and return the manifest's adapters and connection records."""
    root = _require_object(document, {"schema_version", "adapters"}, "manifest")
    if type(root["schema_version"]) is not int or root["schema_version"] != 1:
        raise ManifestError("manifest.schema_version must be 1.")
    if not isinstance(root["adapters"], list):
        raise ManifestError("manifest.adapters must be an array.")

    adapters: list[Adapter] = []
    seen_adapters: set[str] = set()
    for adapter_index, raw_adapter in enumerate(root["adapters"]):
        path = f"manifest.adapters[{adapter_index}]"
        item = _require_object(raw_adapter, {"address", "connections"}, path)
        address = _address(item["address"], f"{path}.address")
        if address in seen_adapters:
            raise ManifestError(f"Duplicate adapter address: {address}.")
        seen_adapters.add(address)
        if not isinstance(item["connections"], list):
            raise ManifestError(f"{path}.connections must be an array.")

        connections: list[Connection] = []
        seen_connections: set[tuple[str, str]] = set()
        names_by_address: dict[str, Optional[str]] = {}
        for connection_index, raw_connection in enumerate(item["connections"]):
            connection_path = f"{path}.connections[{connection_index}]"
            connection = _parse_connection(raw_connection, connection_path)
            unique_key = (connection.address, connection.type)
            if unique_key in seen_connections:
                raise ManifestError(
                    f"Duplicate {connection.type} record for {connection.address} "
                    f"under adapter {address}."
                )
            seen_connections.add(unique_key)
            previous_name = names_by_address.setdefault(connection.address, connection.name)
            if previous_name != connection.name:
                raise ManifestError(
                    f"BLE and BR/EDR records for {connection.address} must use the same name."
                )
            connections.append(connection)
        adapters.append(Adapter(address, tuple(connections)))
    return tuple(adapters)


def load_manifest(path: Path) -> tuple[Adapter, ...]:
    """Read JSON and validate it, rejecting duplicate object properties."""
    try:
        text = path.read_text(encoding="utf-8")
        document = json.loads(
            text,
            object_pairs_hook=_object_without_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except ManifestError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"Cannot read manifest {path}: {exc}") from exc
    return parse_manifest(document)
