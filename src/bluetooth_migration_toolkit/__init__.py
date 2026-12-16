# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Export paired Windows Bluetooth devices and pairing keys as JSON."""

from __future__ import annotations

import argparse
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from typing import Optional

from bth_console import add_version_argument

from .converter import convert_adapters
from .manifest import build_manifest, write_manifest
from .output import ExportConsole
from .reg_parser import parse_registry
from .windows import elevate_if_needed, export_registry_keys, find_psexec, query_names

PROGRAM = "bth-migrate"
OUTPUT_PREFIX = "bluetooth-migration"


def _output_path(
    launcher: Optional[str] = None, now: Optional[datetime] = None
) -> Path:
    if launcher is None:
        launcher = sys.executable if getattr(sys, "frozen", False) else sys.argv[0]
    directory = Path(launcher).resolve().parent
    timestamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    base = f"{OUTPUT_PREFIX}-{timestamp}"
    output = directory / f"{base}.json"
    suffix = 1
    while output.exists():
        output = directory / f"{base}-{suffix}.json"
        suffix += 1
    return output


def _run(args: argparse.Namespace, allow_relaunch: bool) -> int:
    err = ExportConsole(sys.stderr, no_color=args.no_color)
    try:
        elevated_exit = elevate_if_needed(allow_relaunch=allow_relaunch, no_color=args.no_color)
    except (OSError, RuntimeError, ValueError) as exc:
        err.line(f"ERROR  {PROGRAM}: {exc}")
        return 1
    except KeyboardInterrupt:
        return 130
    if elevated_exit is not None:
        return elevated_exit

    output = _output_path()
    try:
        psexec = find_psexec(output.parent, args.pstools_path)
        names = query_names(no_color=args.no_color)
        adapters = convert_adapters(
            parse_registry(export_registry_keys(psexec)), names
        )
        manifest = build_manifest(adapters)
        write_manifest(output, manifest)
    except FileExistsError:
        err.line(f"ERROR  {PROGRAM}: output file already exists: {output}")
        return 1
    except (OSError, RuntimeError, ValueError) as exc:
        err.line(f"ERROR  {PROGRAM}: {exc}")
        return 1
    except KeyboardInterrupt:
        return 130

    ExportConsole(sys.stdout, no_color=args.no_color).summary(adapters, output)
    return 0


def main() -> int:
    """Write one Schema v1 manifest beside the program."""
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Collect paired Windows Bluetooth devices and pairing keys "
        "into a timestamped bluetooth-migration JSON file beside the program.",
    )
    add_version_argument(parser)
    parser.add_argument(
        "-P",
        "--pstools-path",
        type=Path,
        default=None,
        help="Directory containing PsExec.exe (default: PSTools beside the program).",
    )
    parser.add_argument("--no-color", action="store_true", help="disable terminal colors")
    parser.add_argument("--_elevation_report", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if sys.platform != "win32":
        parser.error("This command requires Windows.")

    if args._elevation_report:
        try:
            with open(
                args._elevation_report,
                "w",
                encoding="utf-8",
                errors="backslashreplace",
            ) as stream:
                with redirect_stdout(stream), redirect_stderr(stream):
                    return _run(args, allow_relaunch=False)
        except OSError as exc:
            ExportConsole(sys.stderr, no_color=args.no_color).line(f"ERROR  {PROGRAM}: {exc}")
            return 1
    return _run(args, allow_relaunch=True)
