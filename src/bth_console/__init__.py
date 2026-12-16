# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Terminal styles shared by the Windows and Linux commands."""

from __future__ import annotations

import argparse
import os
from importlib.metadata import PackageNotFoundError, version
from typing import TextIO

BOLD = "1"
DIM = "2"
RED = "1;31"
GREEN = "1;32"
YELLOW = "1;33"
CYAN = "1;36"


def add_version_argument(parser: argparse.ArgumentParser) -> None:
    """Both commands are installed by the bth-migrate distribution."""
    try:
        release = version("bth-migrate")
    except PackageNotFoundError:
        release = "dev"
    parser.add_argument(
        "-v", "--version", action="version", version=f"%(prog)s v{release}"
    )


def _enable_windows_color(stream: TextIO) -> bool:
    import atexit
    import ctypes
    import msvcrt

    try:
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
        kernel = ctypes.WinDLL("kernel32")
        mode = ctypes.c_uint32()
        if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        # ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
        enabled = mode.value | 0x0001 | 0x0004
        if enabled != mode.value:
            if not kernel.SetConsoleMode(handle, enabled):
                return False
            atexit.register(kernel.SetConsoleMode, handle, mode.value)
        return True
    except OSError:
        return False


class Terminal:
    """Choose color per stream so redirected output stays plain."""

    def __init__(self, stream: TextIO, *, no_color: bool = False):
        self.stream = stream
        self.color = (
            not no_color
            and not os.environ.get("NO_COLOR")
            and os.environ.get("TERM") != "dumb"
            and stream.isatty()
            and (os.name != "nt" or _enable_windows_color(stream))
        )

    def style(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def line(self, text: str = "") -> None:
        try:
            print(text, file=self.stream)
        except UnicodeEncodeError as exc:
            # A redirected Windows stream may use a legacy code page.
            print(text.encode(exc.encoding, "backslashreplace").decode(exc.encoding), file=self.stream)

    def message(self, label: str, text: str, code: str) -> None:
        self.line(f"{self.style(label, code)} {text}")
