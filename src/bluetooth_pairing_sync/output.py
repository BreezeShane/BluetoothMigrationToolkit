# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Terminal presentation for sync plans. Show field names, never pairing values."""

from __future__ import annotations

from bth_console import BOLD, CYAN, DIM, GREEN, RED, YELLOW, Terminal

from .matcher import DevicePlan, SyncPlan


class Console(Terminal):
    def plan(self, plan: SyncPlan, *, apply: bool) -> None:
        pending = sum(device.needs_change for device in plan.devices)
        unchanged = len(plan.devices) - pending
        issues = len(plan.issues)
        title = self.style("APPLY PLAN" if apply else "DRY RUN", CYAN)
        count = self.style(str(pending), YELLOW) if pending else "0"
        problems = self.style(str(issues), RED) if issues else "0"
        self.line(f"{title}  |  To change: {count}  |  Unchanged: {unchanged}  |  Issues: {problems}")
        self.line()
        for device in plan.devices:
            self._device(device)
            self.line()
        # Keep the plan ahead of diagnostics even when stdout is buffered.
        self.stream.flush()

    def _device(self, device: DevicePlan) -> None:
        source = device.source.directory
        actions = []
        if source != device.target:
            actions.append("RENAME")
        if device.replacement is not None:
            actions.append("UPDATE")
        status = self.style(" + ".join(actions), YELLOW) if actions else self.style("UNCHANGED", DIM)
        name = self.style(repr(device.name), BOLD)
        self.line(f"{status}  {name}  {' / '.join(device.transports)}")

        if source == device.target:
            self.line(f"    {source}")
        else:
            # The adapter stays put. Only the device address changes.
            for sign, path, color in (("-", source, RED), ("+", device.target, GREEN)):
                self.line(f"  {self.style(sign, color)} {path.parent}/{self.style(path.name, color)}")

        for change in device.fields:
            if change.modified:
                self.line(self.style(f"  ~ [{change.section}] {', '.join(change.modified)}", YELLOW))
            if change.added:
                self.line(self.style(f"  + [{change.section}] {', '.join(change.added)}", GREEN))
