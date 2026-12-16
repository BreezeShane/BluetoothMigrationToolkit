# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Relaunch the Linux command through sudo when elevated access is needed."""

from __future__ import annotations

import os
import subprocess
import sys

from .sync import ApplyError


def request_sudo() -> int:
    """Let sudo handle authentication on the terminal and relay the child status."""
    command = ["sudo", "--", sys.executable]
    environment = None
    if getattr(sys, "frozen", False):
        # Start a fresh one-file instance without reusing the user's extracted runtime.
        environment = {
            key: value for key, value in os.environ.items()
            if not key.startswith("_PYI_") and key != "LD_LIBRARY_PATH"
        }
    else:
        # Keep the current venv, excluding the working directory and PYTHONPATH.
        command.extend(["-I", "-m", "bluetooth_pairing_sync"])
    # sudo may drop NO_COLOR when rebuilding the environment.
    if os.environ.get("NO_COLOR"):
        command.append("--no-color")
    command.extend(["--_sudo-relaunch", *sys.argv[1:]])
    print("Requesting root access to BlueZ storage via sudo.", file=sys.stderr)
    try:
        result = subprocess.run(command, env=environment, check=False)
    except FileNotFoundError as exc:
        raise ApplyError("sudo is unavailable. Run bth-pairing-sync as root.") from exc
    return result.returncode if result.returncode >= 0 else 128 - result.returncode
