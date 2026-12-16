# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise the portable manifest writer and program-location helper."""

import io
import json
import os
import sys
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bluetooth_migration_toolkit as toolkit
from bluetooth_migration_toolkit import _output_path
from bluetooth_migration_toolkit.manifest import build_manifest, write_manifest
from bluetooth_migration_toolkit.output import ExportConsole


class ManifestTests(unittest.TestCase):
    def test_empty_manifest_is_valid_and_formatted(self):
        manifest = build_manifest([])
        self.assertEqual(manifest, {"schema_version": 1, "adapters": []})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bluetooth-migration.json"
            write_manifest(path, manifest)
            raw = path.read_bytes()
            self.assertTrue(raw.endswith(b"\n"))
            self.assertIn(b'\n    "schema_version": 1,', raw)
            self.assertIn(b'\n    "adapters": []', raw)
            self.assertEqual(json.loads(raw), manifest)

    def test_unicode_and_exclusive_creation(self):
        manifest = build_manifest(
            [
                {
                    "address": "AA:BB:CC:DD:EE:FF",
                    "connections": [
                        {
                            "name": "蓝牙键盘",
                            "address": "00:11:22:33:44:55",
                            "type": "BLE",
                            "values": {
                                "ltk": "A" * 32,
                                "erand": 1,
                                "ediv": 2,
                            },
                        }
                    ],
                }
            ]
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bluetooth-migration.json"
            write_manifest(path, manifest)
            original = path.read_bytes()
            self.assertIn('"name": "蓝牙键盘"'.encode("utf-8"), original)
            self.assertEqual(json.loads(original), manifest)
            with self.assertRaises(FileExistsError):
                write_manifest(path, build_manifest([]))
            self.assertEqual(path.read_bytes(), original)

    def test_encoding_failure_leaves_no_file(self):
        manifest = build_manifest(
            [
                {
                    "address": "AA:BB:CC:DD:EE:FF",
                    "connections": [
                        {
                            "name": "\ud800",
                            "address": "00:11:22:33:44:55",
                            "type": "BR/EDR",
                            "values": {"link_key": "A" * 32},
                        }
                    ],
                }
            ]
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bluetooth-migration.json"
            with self.assertRaises(UnicodeEncodeError):
                write_manifest(path, manifest)
            self.assertFalse(path.exists())

    def test_output_is_beside_launcher_with_timestamp(self):
        now = datetime(2026, 12, 15, 16, 30, 0)
        with TemporaryDirectory() as directory:
            app_dir = Path(directory).resolve() / "app"
            app_dir.mkdir()
            launcher = app_dir / "bth-migrate.exe"
            first = _output_path(str(launcher), now)
            self.assertEqual(
                first,
                app_dir / "bluetooth-migration-20261215-163000.json",
            )
            first.write_text("existing", encoding="utf-8")
            second = _output_path(str(launcher), now)
            self.assertEqual(
                second,
                app_dir / "bluetooth-migration-20261215-163000-1.json",
            )
            self.assertEqual(first.read_text(encoding="utf-8"), "existing")


class ExportDisplayTests(unittest.TestCase):
    def test_summary_groups_dual_mode_per_adapter_and_hides_pairing_values(self):
        address = "AB:CD:EF:00:11:22"
        ble = {
            "address": address, "name": "键盘", "type": "BLE",
            "values": {"ltk": "A" * 32, "erand": 987654321, "ediv": 4660},
        }
        classic = {
            "address": address, "name": "键盘", "type": "BR/EDR",
            "values": {"link_key": "B" * 32},
        }
        unnamed = dict(ble, name=None, address="AA:00:11:22:33:44")
        adapters = [
            {"address": "00:11:22:33:44:55", "connections": [ble, unnamed, classic]},
            {"address": "55:44:33:22:11:00", "connections": [classic]},
        ]
        stream = io.StringIO()
        ExportConsole(stream).summary(adapters, Path("export.json"))
        text = stream.getvalue()
        self.assertIn("Adapters: 2  |  Devices: 3  |  Connections: 4", text)
        self.assertEqual(text.count(address), 2)
        self.assertIn(f"+ '键盘'\n    {address}  BLE / BR/EDR", text)
        self.assertIn("! Missing name\n    AA:00:11:22:33:44", text)
        self.assertIn("cannot be matched on Linux", text)
        self.assertIn("SAVED  export.json", text)
        for value in ("A" * 32, "B" * 32, "987654321", "4660", "\033["):
            self.assertNotIn(value, text)

    def test_terminal_color_preserves_plain_summary_and_escapes_device_names(self):
        adapters = [{"address": "00:11:22:33:44:55", "connections": [
            {"address": "AA:BB:CC:DD:EE:FF", "name": "Mouse\n\033[2J", "type": "BLE"},
        ]}]
        for no_color, env, colored in ((False, "", True), (True, "", False), (False, "1", False)):
            stream = io.StringIO()
            with patch.dict(os.environ, TERM="xterm", NO_COLOR=env), patch.object(
                stream, "isatty", return_value=True
            ), patch("bth_console._enable_windows_color", return_value=True):
                ExportConsole(stream, no_color=no_color).summary(adapters, Path("example.json"))
            text = stream.getvalue()
            self.assertEqual("\033[" in text, colored)
            self.assertIn(r"Mouse\n\x1b[2J", text)
            self.assertNotIn("\033[2J", text)
            self.assertIn("example.json", text)

    def test_redirected_legacy_encoding_preserves_export_status(self):
        with io.TextIOWrapper(io.BytesIO(), encoding="ascii") as stream:
            ExportConsole(stream).summary([], Path("程序.json"))
            stream.flush()
            text = stream.buffer.getvalue().decode("ascii")
        self.assertIn("No Bluetooth adapters", text)
        self.assertIn(r"SAVED  \u7a0b\u5e8f.json", text)
        self.assertIn("Protect this file", text)


class FrozenLayoutTests(unittest.TestCase):
    def test_frozen_executable_finds_beside_pstools_and_writes_beside_itself(self):
        registry = "\n".join(
            [
                "Windows Registry Editor Version 5.00",
                "",
                r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
                r"\services\BTHPORT\Parameters\Keys\001122334455",
            ]
        )
        # Wrap the adapter section line in brackets as regedit does.
        registry = registry.replace(
            r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
            r"\services\BTHPORT\Parameters\Keys\001122334455",
            r"[HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
            r"\services\BTHPORT\Parameters\Keys\001122334455]",
        )
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            program_dir = root / "app"
            program_dir.mkdir()
            launcher = program_dir / "bth-migrate.exe"
            launcher.write_bytes(b"")
            pstools_dir = program_dir / "PSTools"
            pstools_dir.mkdir()
            psexec = pstools_dir / "PsExec.exe"
            psexec.write_bytes(b"")
            args = Namespace(pstools_path=None, no_color=False)
            stdout = io.StringIO()
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(launcher)
            ), patch.object(sys, "argv", [str(launcher)]), patch.object(
                toolkit, "elevate_if_needed", return_value=None
            ), patch.object(toolkit, "query_names", return_value={}), patch.object(
                toolkit, "export_registry_keys", return_value=registry
            ) as export, redirect_stdout(stdout):
                self.assertEqual(toolkit._run(args, allow_relaunch=True), 0)
            export.assert_called_once_with(psexec)
            self.assertIn("Devices: 0", stdout.getvalue())
            self.assertIn("No paired devices.", stdout.getvalue())
            manifests = list(program_dir.glob("bluetooth-migration-*.json"))
            self.assertEqual(len(manifests), 1)
            self.assertRegex(
                manifests[0].name, r"^bluetooth-migration-\d{8}-\d{6}\.json$"
            )
            manifest = json.loads(manifests[0].read_text(encoding="utf-8"))
            self.assertEqual(
                manifest,
                {
                    "schema_version": 1,
                    "adapters": [{"address": "00:11:22:33:44:55", "connections": []}],
                },
            )
            self.assertEqual(list(root.rglob("bluetooth-migration-*.json")), manifests)


if __name__ == "__main__":
    unittest.main()
