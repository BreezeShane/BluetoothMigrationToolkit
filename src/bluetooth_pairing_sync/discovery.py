# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Discover BlueZ device names within selected local adapters."""

from __future__ import annotations

import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .info import InfoFileError, read_name
from .manifest import normalize_name

_ADDRESS = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


class DiscoveryError(ValueError):
    """The BlueZ storage tree cannot be safely inventoried."""


@dataclass(frozen=True)
class DeviceConfig:
    directory: Path
    signature: tuple[int, ...]
    content: bytes = field(repr=False)


@dataclass
class AdapterInventory:
    # Even directories without an info file reserve their address.
    occupied: dict[str, Path] = field(default_factory=dict)
    by_name: dict[str, list[DeviceConfig]] = field(default_factory=dict)


def info_signature(path: Path) -> tuple[int, ...]:
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise DiscoveryError(f"Expected a regular BlueZ info file: {path}")
    return (
        metadata.st_dev, metadata.st_ino, metadata.st_size,
        metadata.st_mtime_ns, metadata.st_ctime_ns,
    )


def _scan_adapter(directory: Path) -> AdapterInventory:
    inventory = AdapterInventory()
    for device in sorted(directory.iterdir()):
        if not _ADDRESS.fullmatch(device.name):
            continue
        address = device.name.upper()
        if address in inventory.occupied:
            raise DiscoveryError(f"Duplicate device address under {directory}: {address}")
        inventory.occupied[address] = device
        if not stat.S_ISDIR(device.lstat().st_mode):
            continue
        path = device / "info"
        try:
            signature = info_signature(path)
        except FileNotFoundError:
            continue
        try:
            content = path.read_bytes()
            name = read_name(content)
        except InfoFileError as exc:
            raise DiscoveryError(f"{path}: {exc}") from exc
        if info_signature(path) != signature:
            raise DiscoveryError(f"BlueZ info file changed during discovery: {path}")
        if name:
            inventory.by_name.setdefault(normalize_name(name), []).append(
                DeviceConfig(device, signature, content)
            )
    return inventory


def discover_devices(
    root: Path, addresses: Optional[set[str]] = None
) -> dict[str, AdapterInventory]:
    """Index every named device under each requested adapter, never crossing adapters."""
    if addresses is not None and not addresses:
        return {}
    # lstat propagates permission errors so a restricted preview can request sudo.
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise DiscoveryError(f"Expected a Bluetooth storage directory: {root}")
    adapters: dict[str, AdapterInventory] = {}
    for directory in sorted(root.iterdir()):
        address = directory.name.upper()
        if addresses is not None and address not in addresses:
            continue
        if not _ADDRESS.fullmatch(directory.name) or not stat.S_ISDIR(directory.lstat().st_mode):
            continue
        if address in adapters:
            raise DiscoveryError(f"Duplicate adapter address under {root}: {address}")
        adapters[address] = _scan_adapter(directory)
    return adapters
