# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Internal records parsed from the Windows Bluetooth registry export."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class BREDRConnection:
    """A classic Bluetooth link key entry for a remote device."""

    address: str
    link_key: bytes


@dataclass(frozen=True)
class BLEConnection:
    """A Bluetooth Low Energy long-term key entry for a remote device."""

    address: str
    ltk: bytes
    erand: bytes
    ediv: bytes


Connection = Union[BREDRConnection, BLEConnection]


@dataclass(frozen=True)
class Adapter:
    """A local adapter and the pairing entries stored under it."""

    address: str
    connections: tuple[Connection, ...]
