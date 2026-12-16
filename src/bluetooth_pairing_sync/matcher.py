# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Match devices within each adapter and prepare one change per info file."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .discovery import AdapterInventory, DeviceConfig
from .info import InfoFileError, SectionChanges, update_info
from .manifest import Adapter, Connection, normalize_name


@dataclass(frozen=True)
class DevicePlan:
    name: str
    source: DeviceConfig
    target: Path
    transports: tuple[str, ...]
    fields: tuple[SectionChanges, ...]
    replacement: Optional[bytes] = field(repr=False)

    @property
    def needs_change(self) -> bool:
        return self.source.directory != self.target or self.replacement is not None


@dataclass(frozen=True)
class PlanIssue:
    code: str
    message: str


@dataclass(frozen=True)
class SyncPlan:
    devices: tuple[DevicePlan, ...]
    issues: tuple[PlanIssue, ...]


def _updates(connections: list[Connection]) -> dict[str, dict[str, str]]:
    # Schema v1 already contains the final values. Only INI integers need text.
    updates = {}
    for connection in connections:
        values = connection.values
        if connection.type == "BLE":
            updates["LongTermKey"] = {
                "Key": values["ltk"],
                "Rand": str(values["erand"]),
                "EDiv": str(values["ediv"]),
            }
        else:
            updates["LinkKey"] = {"Key": values["link_key"]}
    return updates


def build_plan(
    adapters: tuple[Adapter, ...], inventory: dict[str, AdapterInventory]
) -> SyncPlan:
    devices: list[DevicePlan] = []
    issues: list[PlanIssue] = []
    for adapter in adapters:
        if not adapter.connections:
            continue
        local = inventory.get(adapter.address)
        if local is None:
            issues.append(PlanIssue("adapter-not-found", adapter.address))
            continue

        # A dual-mode device has two connection records and a single directory.
        grouped: dict[str, list[Connection]] = defaultdict(list)
        for connection in adapter.connections:
            grouped[connection.address].append(connection)
        claimed: dict[Path, str] = {}
        for address, records in grouped.items():
            name = records[0].name
            identity = f"{adapter.address}/{address}"
            if not name or not name.strip():
                issues.append(PlanIssue("missing-name", identity))
                continue
            matches = local.by_name.get(normalize_name(name), [])
            if not matches:
                issues.append(PlanIssue("not-found", f"{identity} {name!r}"))
                continue
            if len(matches) != 1:
                paths = "".join(f"\n    {match.directory}" for match in matches)
                issues.append(PlanIssue("ambiguous-name", f"{identity} {name!r} matches{paths}"))
                continue
            source = matches[0]
            directory = source.directory
            if directory in claimed:
                issues.append(PlanIssue(
                    "source-conflict", f"{directory} matches both {claimed[directory]} and {address}"
                ))
                continue
            claimed[directory] = address
            occupied = local.occupied.get(address)
            if occupied is not None and occupied != directory:
                issues.append(PlanIssue("address-occupied", f"{identity} conflicts with {occupied}"))
                continue

            updates = _updates(records)
            try:
                patched, fields = update_info(source.content, updates)
            except InfoFileError as exc:
                issues.append(PlanIssue("invalid-info", f"{directory / 'info'}: {exc}"))
                continue
            devices.append(DevicePlan(
                name=name,
                source=source,
                target=directory.parent / address,
                transports=tuple(record.type for record in records),
                fields=fields,
                replacement=patched if fields else None,
            ))
    return SyncPlan(tuple(devices), tuple(issues))
