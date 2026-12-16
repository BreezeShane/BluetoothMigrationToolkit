# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Plan and apply BlueZ pairing changes without managing the Bluetooth service."""

from __future__ import annotations

import ctypes
import errno
import os
import stat
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .discovery import DiscoveryError, discover_devices, info_signature
from .manifest import load_manifest
from .matcher import DevicePlan, SyncPlan, build_plan


class ApplyError(RuntimeError):
    """The requested change was refused or could not be committed."""


def prepare(manifest_path: Path, root: Path) -> SyncPlan:
    adapters = load_manifest(manifest_path)
    addresses = {adapter.address for adapter in adapters if adapter.connections}
    return build_plan(adapters, discover_devices(root, addresses))


def _check_privileges() -> None:
    if sys.platform != "linux" or os.geteuid() != 0:
        raise ApplyError("Applying changes requires root privileges on Linux.")


def _rename_noreplace(source: Path, target: Path) -> None:
    # os.rename may silently replace an empty directory created after preflight.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise ApplyError("Directory changes require Linux renameat2 support.")
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    at_fdcwd, rename_noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(target), rename_noreplace):
        error = ctypes.get_errno()
        if error == errno.EEXIST:
            raise ApplyError(f"Target directory occupied: {target}")
        raise OSError(error, os.strerror(error), str(target))


def _verify(device: DevicePlan) -> None:
    source = device.source.directory
    path = source / "info"
    if source.is_symlink() or source.parent.is_symlink() or source.parent.parent.is_symlink():
        raise ApplyError(f"Unexpected symlink in device path: {source}")
    if source != device.target and os.path.lexists(device.target):
        raise ApplyError(f"Target directory occupied: {device.target}")
    if info_signature(path) != device.source.signature:
        raise ApplyError(f"BlueZ info changed after discovery: {path}")


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@dataclass
class _Change:
    device: DevicePlan
    staged: Optional[Path] = None
    backup: Optional[Path] = None
    moved: bool = False
    replaced: bool = False

    def stage(self) -> None:
        content = self.device.replacement
        if content is None:
            return
        source = self.device.source.directory
        metadata = (source / "info").lstat()
        # Keep both temporary paths outside the directory that may be renamed.
        fd, name = tempfile.mkstemp(dir=source.parent, prefix=".bth-sync-", suffix=".tmp")
        self.staged = Path(name)
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fchown(fd, metadata.st_uid, metadata.st_gid)
            os.fchmod(fd, stat.S_IMODE(metadata.st_mode))
            os.fsync(fd)

    def commit(self) -> None:
        _verify(self.device)
        source = self.device.source.directory
        if self.staged is not None:
            path = source / "info"
            backup = self.staged.with_suffix(".bak")
            os.link(path, backup, follow_symlinks=False)
            self.backup = backup
            _sync_directory(source.parent)
            os.replace(self.staged, path)
            self.replaced = True
            self.staged = None
            _sync_directory(source)
        if source != self.device.target:
            _rename_noreplace(source, self.device.target)
            self.moved = True
            _sync_directory(source.parent)

    def rollback(self) -> list[str]:
        errors = []
        source = self.device.source.directory
        if self.moved:
            try:
                _rename_noreplace(self.device.target, source)
                self.moved = False
                _sync_directory(source.parent)
            except (OSError, ApplyError) as exc:
                errors.append(f"Cannot restore directory {source}: {exc}")
        if self.replaced and self.backup is not None:
            directory = self.device.target if self.moved else source
            try:
                os.replace(self.backup, directory / "info")
                self.backup = None
                _sync_directory(directory)
            except OSError as exc:
                errors.append(f"Cannot restore {directory / 'info'}: {exc}")
        return errors

    def cleanup(self, *, committed: bool) -> list[str]:
        errors = []
        for path in (self.staged, self.backup):
            if path is None:
                continue
            if path == self.backup and self.replaced and not committed:
                errors.append(f"Original info retained at {path}")
                continue
            try:
                path.unlink()
            except OSError as exc:
                errors.append(f"Cannot remove {path}: {exc}")
        return errors


def apply_plan(plan: SyncPlan) -> tuple[Path, ...]:
    """Apply a conflict-free plan, retaining originals until all changes succeed."""
    if plan.issues:
        raise ApplyError("Resolve all plan issues before applying changes.")
    changes = [_Change(device) for device in plan.devices if device.needs_change]
    if not changes:
        return ()
    _check_privileges()
    for change in changes:
        _verify(change.device)
    try:
        for change in changes:
            change.stage()
        for change in changes:
            change.commit()
    except (OSError, DiscoveryError, ApplyError, KeyboardInterrupt) as exc:
        errors = []
        for change in reversed(changes):
            errors.extend(change.rollback())
            errors.extend(change.cleanup(committed=False))
        status = "Recovery incomplete: " + "; ".join(errors) if errors else "Changes rolled back."
        raise ApplyError(f"Apply failed: {exc}. {status}") from exc

    errors = [error for change in changes for error in change.cleanup(committed=True)]
    if errors:
        raise ApplyError("Changes applied. Cleanup failed: " + "; ".join(errors))
    return tuple(change.device.target / "info" for change in changes)
