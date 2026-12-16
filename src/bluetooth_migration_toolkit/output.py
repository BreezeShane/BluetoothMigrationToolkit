# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Render the Windows export using only device metadata."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from bth_console import BOLD, CYAN, GREEN, RED, YELLOW, Terminal

_LABELS = {
    "EXPORT": CYAN,
    "ADAPTER": CYAN,
    "+": GREEN,
    "!": YELLOW,
    "SAVED": GREEN,
    "WARNING": YELLOW,
    "ERROR": RED,
}


class ExportConsole(Terminal):
    def line(self, text: str = "") -> None:
        # Elevated processes write plain text. Apply the same label styles on
        # direct output and on replay, using the final destination's settings.
        if self.color:
            body = text.lstrip(" ")
            label, space, detail = body.partition(" ")
            if label in _LABELS:
                indent = text[:len(text) - len(body)]
                if label == "+":
                    detail = self.style(detail, BOLD)
                text = indent + self.style(label, _LABELS[label]) + space + detail
        super().line(text)

    def summary(self, adapters: list[dict], output: Path) -> None:
        groups = []
        connections = 0
        devices = 0
        for adapter in adapters:
            by_address = defaultdict(list)
            for record in adapter["connections"]:
                by_address[record["address"]].append(record)
            groups.append((adapter["address"], by_address))
            devices += len(by_address)
            connections += len(adapter["connections"])

        self.line(
            f"EXPORT  |  Adapters: {len(groups)}  |  Devices: {devices}  |  Connections: {connections}"
        )
        if not groups:
            self.line("  No Bluetooth adapters in the export.")
        missing_names = False
        for adapter_address, group in groups:
            self.line()
            self.line(f"ADAPTER  {adapter_address}")
            if not group:
                self.line("  No paired devices.")
            for address, records in group.items():
                name = records[0]["name"]
                if name:
                    self.line(f"  + {name!r}")
                else:
                    self.line("  ! Missing name")
                    missing_names = True
                transports = " / ".join(record["type"] for record in records)
                self.line(f"    {address}  {transports}")

        self.line()
        self.line(f"SAVED  {output}")
        if missing_names:
            self.line("WARNING  Devices without names cannot be matched on Linux.")
        self.line("WARNING  Protect this file because it contains Bluetooth pairing keys.")
