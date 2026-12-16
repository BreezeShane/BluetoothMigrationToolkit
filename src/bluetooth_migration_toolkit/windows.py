# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Collect Bluetooth names and protected pairing keys on Windows."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

from bth_console import CYAN

from .output import ExportConsole
from .reg_parser import decode_registry

__all__ = [
    "elevate_if_needed",
    "export_registry_keys",
    "find_psexec",
    "query_names",
]

REGISTRY_KEYS = (
    r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
    r"\services\BTHPORT\Parameters\Keys"
)
_PSEXEC_NAMES = ("PsExec.exe", "PsExec64.exe")
_EXPORT_TIMEOUT = 60
_NAME_TIMEOUT = 30
_SEE_MASK_NOCLOSEPROCESS = 0x00000040
_SEE_MASK_NOASYNC = 0x00000100
_SW_HIDE = 0
_INFINITE = 0xFFFFFFFF
_WAIT_OBJECT_0 = 0
_ERROR_CANCELLED = 1223


class _ShellExecuteInfoW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("fMask", ctypes.c_uint32),
        ("hwnd", ctypes.c_void_p),
        ("lpVerb", ctypes.c_wchar_p),
        ("lpFile", ctypes.c_wchar_p),
        ("lpParameters", ctypes.c_wchar_p),
        ("lpDirectory", ctypes.c_wchar_p),
        ("nShow", ctypes.c_int),
        ("hInstApp", ctypes.c_void_p),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", ctypes.c_wchar_p),
        ("hkeyClass", ctypes.c_void_p),
        ("dwHotKey", ctypes.c_uint32),
        ("hIcon", ctypes.c_void_p),
        ("hProcess", ctypes.c_void_p),
    ]


def _system_root() -> Path:
    root = os.environ.get("SystemRoot")
    if not root:
        raise RuntimeError("Cannot locate Windows system tools without SystemRoot.")
    return Path(root)


def _devices_script_path() -> Path:
    if getattr(sys, "frozen", False):
        bundle_root = getattr(sys, "_MEIPASS", None)
        if isinstance(bundle_root, str):
            return Path(bundle_root) / "bluetooth_migration_toolkit" / "devices.ps1"
    return Path(__file__).with_name("devices.ps1")


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _elevation_command(
    frozen: bool, executable: str, argv: list[str]
) -> tuple[str, str]:
    """Return the program and parameters used to relaunch through UAC."""
    if not argv:
        raise ValueError("Cannot relaunch without a program path.")
    if frozen:
        return executable, subprocess.list2cmdline(argv[1:])
    launcher = Path(argv[0])
    if launcher.suffix.lower() == ".exe":
        return str(launcher.resolve()), subprocess.list2cmdline(argv[1:])
    script = str(launcher.resolve())
    return executable, subprocess.list2cmdline([script, *argv[1:]])


def elevate_if_needed(allow_relaunch: bool = True, *, no_color: bool = False) -> Optional[int]:
    """Relaunch through UAC when needed and replay the elevated output."""
    if _is_admin():
        return None
    if not allow_relaunch:
        raise PermissionError("Administrator privileges are required.")

    err = ExportConsole(sys.stderr, no_color=no_color)
    err.line(err.style("Requesting administrator privileges...", CYAN))
    with tempfile.TemporaryDirectory(prefix="bth-migrate-uac-") as report_dir:
        report_path = Path(report_dir) / "result.txt"
        # Create the report as the unelevated owner so the elevated child can
        # write it through the inherited Administrators ACE while the parent
        # can still read it through OWNER RIGHTS on newer Python versions.
        report_path.touch()
        file, parameters = _elevation_command(
            bool(getattr(sys, "frozen", False)),
            sys.executable,
            [*sys.argv, "--_elevation_report", str(report_path)],
        )
        info = _ShellExecuteInfoW()
        info.cbSize = ctypes.sizeof(_ShellExecuteInfoW)
        info.fMask = _SEE_MASK_NOCLOSEPROCESS | _SEE_MASK_NOASYNC
        info.lpVerb = "runas"
        info.lpFile = file
        info.lpParameters = parameters
        info.lpDirectory = os.getcwd()
        info.nShow = _SW_HIDE

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(_ShellExecuteInfoW)]
        shell32.ShellExecuteExW.restype = ctypes.c_int
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        if not shell32.ShellExecuteExW(ctypes.byref(info)):
            error = ctypes.get_last_error()
            if error == _ERROR_CANCELLED:
                raise PermissionError(
                    "Administrator privileges are required, "
                    "but the UAC request was cancelled."
                )
            raise RuntimeError(
                f"Could not request administrator privileges "
                f"(Windows error {error})."
            )
        if not info.hProcess:
            raise RuntimeError("Windows did not provide the elevated process handle.")

        try:
            wait = kernel32.WaitForSingleObject(info.hProcess, _INFINITE)
            if wait != _WAIT_OBJECT_0:
                raise RuntimeError(
                    f"Could not wait for the elevated process (wait result {wait})."
                )
            exit_code = ctypes.c_uint32()
            if not kernel32.GetExitCodeProcess(
                info.hProcess, ctypes.byref(exit_code)
            ):
                error = ctypes.get_last_error()
                raise RuntimeError(
                    "Could not read the elevated process exit code "
                    f"(Windows error {error})."
                )
            code = int(exit_code.value)
        finally:
            kernel32.CloseHandle(info.hProcess)

        report = ""
        if report_path.is_file():
            report = report_path.read_text(encoding="utf-8", errors="replace")
        if report:
            destination = ExportConsole(sys.stdout, no_color=no_color) if code == 0 else err
            for line in report.splitlines():
                destination.line(line)
        elif code != 0:
            err.line(f"ERROR  bth-migrate: elevated process exited with code {code}.")
        return code


def _psexec_in(directory: Path) -> Optional[Path]:
    for name in _PSEXEC_NAMES:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    if directory.is_dir():
        by_lower_name = {
            entry.name.lower(): entry for entry in directory.iterdir() if entry.is_file()
        }
        for name in _PSEXEC_NAMES:
            candidate = by_lower_name.get(name.lower())
            if candidate is not None:
                return candidate
    return None


def find_psexec(program_dir: Path, custom_path: Optional[Path] = None) -> Path:
    """Locate PsExec from the optional argument or the default PSTools folder."""
    if custom_path is not None:
        candidate = custom_path.expanduser()
        if candidate.is_file():
            return candidate
        if not candidate.is_dir():
            raise RuntimeError(f"PsTools path not found: {candidate}")
        directory = candidate
    else:
        directory = program_dir / "PSTools"

    executable = _psexec_in(directory)
    if executable is None:
        raise RuntimeError(
            f"PsTools not found: expected PsExec.exe in {directory}. "
            "Download PsTools from "
            "https://learn.microsoft.com/sysinternals/downloads/pstools, "
            "extract it beside the program (by default in a PSTools folder), "
            "or pass --pstools-path."
        )
    return executable


def query_names(*, no_color: bool = False) -> dict[str, str]:
    """Return friendly Bluetooth device names keyed by their address."""
    powershell = (
        _system_root() / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    )
    script = _devices_script_path().read_text(encoding="utf-8")
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=_NAME_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(
            "Windows PowerShell 5.1 is required to query Bluetooth device names."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            "Windows did not return Bluetooth device names within 30 seconds."
        ) from exc
    if result.returncode:
        raise RuntimeError(
            f"Windows Bluetooth name query failed (PowerShell exit {result.returncode})."
        )
    names, pnp_ok, endpoints_ok = _parse_names(result.stdout)
    if not pnp_ok and not endpoints_ok:
        raise RuntimeError(
            "Windows could not collect Bluetooth device names from PnP "
            "or paired endpoints."
        )
    if not pnp_ok:
        ExportConsole(sys.stderr, no_color=no_color).line(
            "WARNING  PnP device name lookup failed. Using paired endpoint names."
        )
    if not endpoints_ok:
        ExportConsole(sys.stderr, no_color=no_color).line(
            "WARNING  Paired endpoint name lookup failed. Using PnP names."
        )
    return names


def _parse_names(payload: bytes) -> tuple[dict[str, str], bool, bool]:
    try:
        document = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("Windows returned an unreadable Bluetooth name map.") from exc
    if not isinstance(document, dict):
        raise ValueError("Windows returned an invalid Bluetooth name map.")
    entries = document.get("names")
    if entries is None:
        entries = {}
    if not isinstance(entries, dict):
        raise ValueError("Windows returned an invalid Bluetooth name map.")
    pnp_ok = document.get("pnp_ok")
    endpoints_ok = document.get("endpoints_ok")
    if not isinstance(pnp_ok, bool) or not isinstance(endpoints_ok, bool):
        raise ValueError("Windows returned an invalid Bluetooth name map.")
    names: dict[str, str] = {}
    for address, name in entries.items():
        if not isinstance(address, str) or not isinstance(name, str):
            raise ValueError("Windows returned an invalid Bluetooth name map.")
        names[address] = name
    return names, pnp_ok, endpoints_ok


def export_registry_keys(psexec: Path) -> str:
    """Export the SYSTEM-only BTHPORT key tree using PsExec and regedit."""
    regedit = _system_root() / "regedit.exe"
    with tempfile.TemporaryDirectory(prefix="bth-migrate-") as directory:
        export_path = Path(directory) / "btkeys.reg"
        command = [
            str(psexec),
            "-accepteula",
            "-nobanner",
            "-s",
            str(regedit),
            "/e",
            str(export_path),
            REGISTRY_KEYS,
        ]
        try:
            result = subprocess.run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=_EXPORT_TIMEOUT,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(f"Could not execute PsExec: {psexec}") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                "PsExec did not finish exporting Bluetooth pairing keys within "
                f"{_EXPORT_TIMEOUT} seconds."
            ) from exc
        if result.returncode:
            raise RuntimeError(
                "PsExec failed to export Bluetooth pairing keys "
                f"(exit {result.returncode})."
            )
        if not export_path.is_file():
            raise RuntimeError(
                "PsExec did not create the Bluetooth registry export. "
                "Check that PsTools is allowed to run as SYSTEM."
            )
        data = export_path.read_bytes()
    if not data:
        raise RuntimeError("Windows produced an empty Bluetooth registry export.")
    return decode_registry(data)
