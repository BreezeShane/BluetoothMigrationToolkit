# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise registry export parsing, field conversion and dependency lookup."""

import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bluetooth_migration_toolkit.converter import convert_adapters, format_address
from bluetooth_migration_toolkit.reg_parser import decode_registry, parse_registry
from bluetooth_migration_toolkit.windows import (
    _devices_script_path,
    _elevation_command,
    _parse_names,
    elevate_if_needed,
    export_registry_keys,
    find_psexec,
    query_names,
)

ROOT = (
    r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
    r"\services\BTHPORT\Parameters\Keys"
)
HEADER = "Windows Registry Editor Version 5.00"
LINK_KEY = bytes(range(16))
LTK = bytes.fromhex("A0A1A2A3A4A5A6A7A8A9AAABACADAEAF")
ERAND = bytes.fromhex("0102030405060708")
ERAND_VALUE = 0x0807060504030201
EDIV_VALUE = 0x1234

REGISTRY = "\r\n".join(
    [
        HEADER,
        "",
        f"[{ROOT}]",
        "",
        f"[{ROOT}\\001122334455]",
        '"AaBbCcDdEeFf"=hex:' + ",".join(f"{b:02X}" for b in LINK_KEY),
        "",
        f"[{ROOT}\\001122334455\\112233445566]",
        '"LTK"=hex:' + ",".join(f"{b:02X}" for b in LTK),
        '"ERand"=hex:01,02,03,04,05,06,07,08',
        '"EDIV"=dword:00001234',
        '"KeyLength"=dword:00000010',
        '"AddressType"=dword:00000001',
        "",
        f"[{ROOT}\\001122334455\\AABBCCDDEEFF]",
        '"LTK"=hex:' + ",".join(f"{b:02X}" for b in LTK),
        '"ERand"=hex(b):01,02,03,04,05,06,07,08',
        '"EDIV"=hex:34,12',
        "",
        f"[{ROOT}\\A0B1C2D3E4F5]",
        "",
    ]
)


class RegistryParserTests(unittest.TestCase):
    def test_utf16_crlf_multiple_adapters_and_dual_transport(self):
        adapters = parse_registry(decode_registry(REGISTRY.encode("utf-16")))
        self.assertEqual([adapter.address for adapter in adapters], ["001122334455", "A0B1C2D3E4F5"])

        names = {
            "AaBbCcDdEeFf": " Headphones ",
            "11:22:33:44:55:66": "蓝牙键盘",
        }
        converted = convert_adapters(adapters, names)
        self.assertEqual(
            converted,
            [
                {
                    "address": "00:11:22:33:44:55",
                    "connections": [
                        {
                            "name": "Headphones",
                            "address": "AA:BB:CC:DD:EE:FF",
                            "type": "BR/EDR",
                            "values": {"link_key": LINK_KEY.hex().upper()},
                        },
                        {
                            "name": "蓝牙键盘",
                            "address": "11:22:33:44:55:66",
                            "type": "BLE",
                            "values": {
                                "ltk": LTK.hex().upper(),
                                "erand": ERAND_VALUE,
                                "ediv": EDIV_VALUE,
                            },
                        },
                        {
                            "name": "Headphones",
                            "address": "AA:BB:CC:DD:EE:FF",
                            "type": "BLE",
                            "values": {
                                "ltk": LTK.hex().upper(),
                                "erand": ERAND_VALUE,
                                "ediv": EDIV_VALUE,
                            },
                        },
                    ],
                },
                {"address": "A0:B1:C2:D3:E4:F5", "connections": []},
            ],
        )
        self.assertEqual(ERAND.hex().upper(), "0102030405060708")

    def test_continuation_line_and_no_bom_utf16(self):
        text = "\n".join(
            [
                HEADER,
                "",
                f"[{ROOT}\\001122334455]",
                '"aabbccddeeff"=hex:00,01,02,03,04,05,06,07,\\',
                "  08,09,0A,0B,0C,0D,0E,0F",
            ]
        )
        for data in (
            text.encode("utf-16-le"),
            text.encode("utf-8-sig"),
        ):
            with self.subTest(encoding=data[:4]):
                adapters = parse_registry(decode_registry(data))
                converted = convert_adapters(adapters)
                self.assertEqual(
                    converted[0]["connections"][0]["values"],
                    {"link_key": LINK_KEY.hex().upper()},
                )

    def test_missing_name_is_null_and_empty_name_is_null(self):
        text = "\n".join(
            [
                HEADER,
                "",
                f"[{ROOT}\\001122334455]",
                '"aabbccddeeff"=hex:' + ",".join(f"{b:02X}" for b in LINK_KEY),
            ]
        )
        adapters = parse_registry(text)
        converted = convert_adapters(adapters, {"aabbccddeeff": "   "})
        self.assertIsNone(converted[0]["connections"][0]["name"])

    def test_missing_root_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "does not contain"):
            parse_registry(HEADER + "\n")

    def test_incomplete_ble_entry_is_an_error(self):
        text = "\n".join(
            [
                HEADER,
                "",
                f"[{ROOT}\\001122334455\\112233445566]",
                '"LTK"=hex:' + ",".join(f"{b:02X}" for b in LTK),
                '"EDIV"=dword:00001234',
            ]
        )
        with self.assertRaisesRegex(ValueError, "missing ERAND"):
            parse_registry(text)

    def test_wrong_registry_type_is_an_error(self):
        text = "\n".join(
            [
                HEADER,
                "",
                f"[{ROOT}\\001122334455\\112233445566]",
                '"LTK"="not bytes"',
                '"ERand"=hex:01,02,03,04,05,06,07,08',
                '"EDIV"=dword:00001234',
            ]
        )
        with self.assertRaisesRegex(ValueError, "unexpected registry type"):
            parse_registry(text)

    def test_malformed_hex_is_an_error(self):
        text = "\n".join(
            [
                HEADER,
                "",
                f"[{ROOT}\\001122334455]",
                '"aabbccddeeff"=hex:00,ZZ',
            ]
        )
        with self.assertRaisesRegex(ValueError, "Malformed hex"):
            parse_registry(text)

    def test_invalid_key_lengths_and_ediv_range_are_errors(self):
        cases = [
            (
                f"[{ROOT}\\001122334455]\n"
                f'"aabbccddeeff"=hex:{",".join(["00"] * 15)}',
                "not 16 bytes",
            ),
            (
                f"[{ROOT}\\001122334455\\112233445566]\n"
                f'"LTK"=hex:{",".join(["A0"] * 16)}\n'
                '"ERand"=hex:01,02,03,04,05,06,07\n'
                '"EDIV"=dword:00001234',
                "not 8 bytes",
            ),
            (
                f"[{ROOT}\\001122334455\\112233445566]\n"
                f'"LTK"=hex:{",".join(["A0"] * 16)}\n'
                '"ERand"=hex:01,02,03,04,05,06,07,08\n'
                '"EDIV"=dword:00010000',
                "exceeds 16 bits",
            ),
        ]
        for body, reason in cases:
            text = HEADER + "\n\n" + f"[{ROOT}]\n" + body
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                convert_adapters(parse_registry(text))

    def test_format_address_rejects_invalid_values(self):
        self.assertEqual(format_address("aabbccddeeff"), "AA:BB:CC:DD:EE:FF")
        self.assertEqual(format_address("aa-bb-cc-dd-ee-ff"), "AA:BB:CC:DD:EE:FF")
        for value in ("", "AABBCCDDEEF", "GG:BB:CC:DD:EE:FF", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                format_address(value)

    def test_decode_registry_fallbacks(self):
        text = f"{HEADER}\r\n"
        self.assertEqual(decode_registry(text.encode("utf-16")), text)
        self.assertEqual(decode_registry(text.encode("utf-16-be")), text)
        self.assertEqual(decode_registry(text.encode("utf-8-sig")), text)
        self.assertEqual(decode_registry(b"\xff"), "\xff")


class WindowsHelperTests(unittest.TestCase):
    def test_find_psexec_default_and_custom(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            default = root / "PSTools"
            default.mkdir()
            exe = default / "PsExec.exe"
            exe.write_bytes(b"")
            self.assertEqual(find_psexec(root), exe)

            custom = root / "custom"
            custom.mkdir()
            lower = custom / "psexec.exe"
            lower.write_bytes(b"")
            self.assertEqual(find_psexec(root, custom), lower)
            self.assertEqual(find_psexec(root, lower), lower)

    def test_find_psexec_errors_are_actionable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "PSTools") as error:
                find_psexec(root)
            self.assertIn("--pstools-path", str(error.exception))
            with self.assertRaisesRegex(RuntimeError, "PsTools path not found"):
                find_psexec(root, root / "missing")

    def test_elevation_command_for_frozen_script_and_launcher(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "__main__.py"
            script.write_text("", encoding="utf-8")
            launcher = root / "bth-migrate.exe"
            launcher.write_bytes(b"")
            interpreter = "/path/to/python"
            self.assertEqual(
                _elevation_command(
                    False,
                    interpreter,
                    [str(script), "--pstools-path", "PSTools"],
                ),
                (
                    interpreter,
                    f"{script.resolve()} --pstools-path PSTools",
                ),
            )
            self.assertEqual(
                _elevation_command(
                    False,
                    interpreter,
                    [str(launcher), "--pstools-path", "PSTools"],
                ),
                (str(launcher.resolve()), "--pstools-path PSTools"),
            )
            self.assertEqual(
                _elevation_command(True, str(launcher), [str(launcher), "--version"]),
                (str(launcher), "--version"),
            )
            with self.assertRaises(ValueError):
                _elevation_command(True, str(launcher), [])

    def test_parse_names_validates_output(self):
        self.assertEqual(
            _parse_names(
                b'{"names":{"aabbccddeeff":"Keyboard"},'
                b'"pnp_ok":true,"endpoints_ok":true}'
            ),
            ({"aabbccddeeff": "Keyboard"}, True, True),
        )
        self.assertEqual(
            _parse_names(b'{"names":null,"pnp_ok":true,"endpoints_ok":false}'),
            ({}, True, False),
        )
        self.assertEqual(
            _parse_names(b'{"pnp_ok":false,"endpoints_ok":false}'),
            ({}, False, False),
        )
        for output in (
            b"",
            b"null",
            b"[]",
            b'{"names":[],"pnp_ok":true,"endpoints_ok":true}',
            b'{"names":{"a":"b":1},"pnp_ok":true,"endpoints_ok":true}',
            b'{"names":{},"pnp_ok":true}',
            b'{"names":{},"pnp_ok":1,"endpoints_ok":true}',
            b"\xff",
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                _parse_names(output)

    def _query_names(self, payload: bytes) -> dict[str, str]:
        result = CompletedProcess([], 0, payload)
        with patch(
            "bluetooth_migration_toolkit.windows._system_root",
            return_value=Path("/win"),
        ), patch(
            "bluetooth_migration_toolkit.windows.subprocess.run",
            return_value=result,
        ):
            return query_names()

    def test_query_names_reports_failures_and_warnings(self):
        with self.assertRaisesRegex(RuntimeError, "could not collect"):
            self._query_names(
                b'{"names":{},"pnp_ok":false,"endpoints_ok":false}'
            )

        stderr = io.StringIO()
        with redirect_stderr(stderr):
            names = self._query_names(
                b'{"names":{"aabbccddeeff":"Keyboard"},'
                b'"pnp_ok":false,"endpoints_ok":true}'
            )
        self.assertEqual(names, {"aabbccddeeff": "Keyboard"})
        self.assertIn("PnP device name lookup failed", stderr.getvalue())

        stderr = io.StringIO()
        with redirect_stderr(stderr):
            names = self._query_names(b'{"names":{},"pnp_ok":true,"endpoints_ok":false}')
        self.assertEqual(names, {})
        self.assertIn("Paired endpoint name lookup failed", stderr.getvalue())

    def test_elevated_child_never_relaunches(self):
        with patch(
            "bluetooth_migration_toolkit.windows._is_admin", return_value=False
        ), patch(
            "bluetooth_migration_toolkit.windows.ctypes.WinDLL", create=True
        ) as load_library:
            with self.assertRaisesRegex(PermissionError, "Administrator privileges"):
                elevate_if_needed(allow_relaunch=False)
        load_library.assert_not_called()

    def test_registry_export_uses_editor_in_windows_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "regedit.exe").write_bytes(b"")
            exported_paths = []

            def run_export(command, **kwargs):
                export_option = command.index("/e")
                if not Path(command[export_option - 1]).is_file():
                    return CompletedProcess(command, 2)
                destination = Path(command[export_option + 1])
                exported_paths.append(destination)
                destination.write_bytes(REGISTRY.encode("utf-16"))
                return CompletedProcess(command, 0)

            with patch(
                "bluetooth_migration_toolkit.windows._system_root", return_value=root
            ), patch(
                "bluetooth_migration_toolkit.windows.subprocess.run",
                side_effect=run_export,
            ):
                adapters = parse_registry(export_registry_keys(root / "PsExec.exe"))
            self.assertEqual(
                [adapter.address for adapter in adapters],
                ["001122334455", "A0B1C2D3E4F5"],
            )
            self.assertFalse(exported_paths[0].exists())

    def test_devices_script_path_in_source_and_frozen_builds(self):
        self.assertTrue(_devices_script_path().is_file())
        with TemporaryDirectory() as directory:
            package = Path(directory) / "bluetooth_migration_toolkit"
            package.mkdir()
            script = package / "devices.ps1"
            script.write_text("", encoding="utf-8")
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "_MEIPASS", directory, create=True
            ):
                self.assertEqual(_devices_script_path(), script)


if __name__ == "__main__":
    unittest.main()
