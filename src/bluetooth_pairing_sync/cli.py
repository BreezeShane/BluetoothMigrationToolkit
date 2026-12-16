# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Command-line interface for Linux BlueZ pairing synchronization."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from bth_console import CYAN, GREEN, RED, YELLOW, add_version_argument

from .manifest import load_manifest
from .output import Console
from .privileges import request_sudo
from .sync import ApplyError, apply_plan, prepare

PROGRAM = "bth-pairing-sync"
DEFAULT_ROOT = Path("/var/lib/bluetooth")


def _run(args: argparse.Namespace, out: Console, err: Console) -> int:
    is_root = os.geteuid() == 0
    if args._sudo_relaunch and not is_root:
        raise ApplyError("sudo did not grant root access. Run bth-pairing-sync as root.")

    if args.apply and not is_root:
        # Reject invalid and empty inputs before prompting or touching BlueZ storage.
        if not any(adapter.connections for adapter in load_manifest(args.manifest)):
            out.line("No changes needed.")
            return 0
        return request_sudo()

    try:
        plan = prepare(args.manifest, args.storage_root)
    except PermissionError:
        if is_root:
            raise
        return request_sudo()

    out.plan(plan, apply=args.apply)
    if plan.issues:
        for issue in plan.issues:
            err.line(err.style(f"ISSUE [{issue.code}]", RED))
            err.line(f"  {issue.message}")
            err.line()
        err.message("BLOCKED", "Unresolved issues. No changes applied.", RED)
        return 2
    if not any(device.needs_change for device in plan.devices):
        out.line(out.style("No changes needed.", GREEN))
    elif args.apply:
        for path in apply_plan(plan):
            out.message("APPLIED", str(path), GREEN)
    else:
        out.message("Preview only.", "Stop the Bluetooth service manually before using --apply.", CYAN)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Synchronize a Schema v1 manifest with existing Linux BlueZ devices.",
        epilog="The command requests sudo when needed. Manage the Bluetooth service manually.",
    )
    add_version_argument(parser)
    parser.add_argument("manifest", type=Path, help="Schema v1 JSON manifest")
    parser.add_argument(
        "--storage-root", type=Path, default=DEFAULT_ROOT,
        help=f"BlueZ storage directory (default: {DEFAULT_ROOT})",
    )
    parser.add_argument("--no-color", action="store_true", help="disable terminal colors")
    parser.add_argument("--_sudo-relaunch", action="store_true", help=argparse.SUPPRESS)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--dry-run", action="store_true", help="preview only (default)")
    actions.add_argument(
        "--apply", action="store_true",
        help="write changes after you have stopped the Bluetooth service",
    )
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Bluetooth pairing synchronization requires Linux.")

    out = Console(sys.stdout, no_color=args.no_color)
    err = Console(sys.stderr, no_color=args.no_color)

    # The original invocation owns both reminders, including on cancellation or failure.
    remind = args.apply and not args._sudo_relaunch
    if remind:
        err.message("WARNING", "Make sure the Bluetooth service is stopped.", YELLOW)
        err.line("  A running service may overwrite changes. Manage it manually.")
    try:
        return _run(args, out, err)
    except (ApplyError, OSError, ValueError) as exc:
        err.message("ERROR", f"{PROGRAM}: {exc}", RED)
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        if remind:
            err.message("REMINDER", "If you stopped the Bluetooth service, start it again when ready.", CYAN)
