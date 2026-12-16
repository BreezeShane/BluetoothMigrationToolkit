# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise Linux synchronization using synthetic manifests and temporary storage."""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from bluetooth_migration_toolkit.manifest import build_manifest, write_manifest
from bluetooth_pairing_sync import main
from bluetooth_pairing_sync.discovery import DiscoveryError
from bluetooth_pairing_sync.info import InfoFileError, read_name, update_info
from bluetooth_pairing_sync.manifest import ManifestError, load_manifest, parse_manifest
from bluetooth_pairing_sync.sync import ApplyError, apply_plan, prepare


ADAPTER = "00:11:22:33:44:55"
SECOND = "10:20:30:40:50:60"
OLD = "AA:BB:CC:DD:EE:FF"
NEW = "11:22:33:44:55:66"
OTHER = "CC:CC:CC:CC:CC:CC"
LTK = "00112233445566778899AABBCCDDEEFF"
LINK = "FFEEDDCCBBAA99887766554433221100"


def connection(name="Keyboard", address=NEW, kind="BLE"):
    values = (
        {"ltk": LTK, "erand": 578437695752307201, "ediv": 4660}
        if kind == "BLE" else {"link_key": LINK}
    )
    return {"name": name, "address": address, "type": kind, "values": values}


def manifest(*connections):
    return build_manifest([{"address": ADAPTER, "connections": list(connections)}])


class VersionTests(unittest.TestCase):
    def test_version_without_manifest_or_elevation(self):
        for flag in ("-v", "--version"):
            stdout, stderr = io.StringIO(), io.StringIO()
            with self.subTest(flag=flag), patch.object(
                sys, "argv", ["bth-pairing-sync", flag]
            ), patch("bth_console.version", return_value="2.3.4"), redirect_stdout(
                stdout
            ), redirect_stderr(stderr), self.assertRaises(SystemExit) as result:
                main()
            self.assertEqual(result.exception.code, 0)
            self.assertEqual(stdout.getvalue(), "bth-pairing-sync v2.3.4\n")
            self.assertEqual(stderr.getvalue(), "")


class ManifestTests(unittest.TestCase):
    def test_rejects_malformed_or_conflicting_manifest_before_discovery(self):
        for document in (
            {"schema_version": True, "adapters": []},
            {"schema_version": 2, "adapters": []},
            manifest(connection(address="../info")),
            manifest(connection(kind="LE")),
            manifest(connection(), connection()),
            manifest(connection(), connection("Different", kind="BR/EDR")),
            manifest(dict(connection(), extra=True)),
        ):
            with self.assertRaises(ManifestError):
                parse_manifest(document)
        for key, bad in (("erand", True), ("erand", 2**64), ("ediv", -1),
                         ("ediv", 65536), ("ltk", LTK.lower())):
            item = connection()
            item["values"][key] = bad
            with self.assertRaises(ManifestError):
                parse_manifest(manifest(item))

    def test_duplicate_json_properties_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            path.write_text('{"schema_version":1,"schema_version":1,"adapters":[]}', encoding="utf-8")
            with self.assertRaises(ManifestError):
                load_manifest(path)


class InfoTests(unittest.TestCase):
    def test_exact_sections_preserve_unrelated_keys_and_original_line_endings(self):
        original = (
            b"[General]\r\nName=Key=board 100%\r\nSupportedTechnologies=BR/EDR;\r\n"
            b"[LongTermKey]\r\nKey = old\r\nAuthenticated=1\r\nEncSize=16\r\n"
            b"EDiv=1\r\nRand=2\r\n# keep\r\n[PeripheralLongTermKey]\r\nKey=old\r\n"
            b"[SlaveLongTermKey]\r\nKey=old\r\n[LinkKey]\r\nKey=old"
        )
        self.assertEqual(read_name(original), "Key=board 100%")
        result, _ = update_info(original, {"LongTermKey": {"Key": LTK, "Rand": "0", "EDiv": "7"}})
        expected = original.replace(b"Key = old", b"Key = " + LTK.encode())
        self.assertEqual(result, expected.replace(b"EDiv=1\r\nRand=2", b"EDiv=7\r\nRand=0"))

    def test_insert_missing_keys_in_two_sections_and_preserve_last_line(self):
        original = b"[LinkKey]\nType=4\n[LongTermKey]\nKey=old"
        fields = {"LinkKey": {"Key": LINK}, "LongTermKey": {"Key": LTK, "Rand": "0"}}
        result, _ = update_info(original, fields)
        self.assertEqual(result, f"[LinkKey]\nKey={LINK}\nType=4\n[LongTermKey]\nRand=0\nKey={LTK}".encode())

    def test_ambiguous_or_malformed_info_does_not_expose_bad_line(self):
        for text in ("[LinkKey]\nKey=a\nKey=b", "[LinkKey]\n[LinkKey]", "[General]\n" + LTK):
            with self.assertRaises(InfoFileError) as error:
                update_info(text.encode(), {"LinkKey": {"Key": LINK}})
            self.assertNotIn(LTK, str(error.exception))


@unittest.skipUnless(sys.platform == "linux", "BlueZ uses Linux MAC-address directories")
class StorageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root / "manifest.json"
        self.adapter = self.root / ADAPTER

    def write_info(self, name="Keyboard", address=OLD, *, adapter=ADAPTER, extra=""):
        directory = self.root / adapter / address
        directory.mkdir(parents=True)
        path = directory / "info"
        path.write_text(f"[General]\nName={name}\nTrusted=true\n{extra}", encoding="utf-8")
        return path

    def plan(self, *entries):
        self.manifest.unlink(missing_ok=True)
        write_manifest(self.manifest, manifest(*entries))
        return prepare(self.manifest, self.root)

    def apply(self, plan):
        with patch("bluetooth_pairing_sync.sync._check_privileges"):
            return apply_plan(plan)

    def test_scans_every_device_on_selected_adapter_only(self):
        self.write_info(" CAFÉ ", adapter=SECOND)
        self.write_info("Unrelated", address=NEW)
        self.write_info("Cafe\u0301", address=OLD, extra="SupportedTechnologies=BR/EDR;\n")
        self.write_info("CAFÉ", address=OTHER, adapter=SECOND).write_bytes(b"\xff")
        (self.adapter / "cache").mkdir()
        (self.adapter / "settings").write_bytes(b"invalid")
        plan = self.plan(connection(" CAFÉ ", OTHER))
        self.assertFalse(plan.issues)
        self.assertEqual(plan.devices[0].source.directory, self.adapter / OLD)
        self.assertEqual(plan.devices[0].target, self.adapter / OTHER)

    def test_missing_adapter_empty_adapter_and_missing_names_are_distinct(self):
        self.write_info(adapter=SECOND)
        self.assertEqual(self.plan(connection()).issues[0].code, "adapter-not-found")
        self.adapter.mkdir()
        self.assertEqual(self.plan(connection()).issues[0].code, "not-found")
        self.write_info(name="", address=NEW)
        self.assertEqual(self.plan(connection()).issues[0].code, "not-found")
        self.assertEqual(self.plan(connection(None)).issues[0].code, "missing-name")

    def test_ambiguity_and_multiple_mappings_block_all_changes(self):
        source = self.write_info()
        original = source.read_bytes()
        conflict = self.plan(connection(), connection(address=OTHER))
        self.assertEqual(conflict.issues[0].code, "source-conflict")
        with self.assertRaises(ApplyError):
            apply_plan(conflict)
        self.assertEqual(source.read_bytes(), original)
        self.write_info(" keyboard ", NEW)
        self.assertEqual(self.plan(connection()).issues[0].code, "ambiguous-name")

    def test_occupied_target_without_info_or_dangling_link_is_never_replaced(self):
        source = self.write_info()
        target = self.adapter / NEW
        target.mkdir()
        self.assertEqual(self.plan(connection()).issues[0].code, "address-occupied")
        target.rmdir()
        target.symlink_to(self.root / "missing")
        self.assertEqual(self.plan(connection()).issues[0].code, "address-occupied")
        self.assertTrue(source.exists())

    def test_symlinked_info_is_rejected(self):
        path = self.write_info()
        path.rename(self.root / "outside")
        path.symlink_to(self.root / "outside")
        with self.assertRaises(DiscoveryError):
            self.plan(connection())

    def test_cli_preview_does_not_write_or_print_keys(self):
        path = self.write_info(extra=f"[LinkKey]\nKey={LINK}\n")
        before = path.read_bytes()
        write_manifest(self.manifest, manifest(connection()))
        argv = ["bth-pairing-sync", str(self.manifest), "--storage-root", str(self.root)]
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output), redirect_stderr(output), patch(
            "os.geteuid", return_value=1000
        ), patch("subprocess.run") as run:
            self.assertEqual(main(), 0)
            run.assert_not_called()
        self.assertIn("Stop the Bluetooth service manually", output.getvalue())
        self.assertIn(f"- {self.adapter / OLD}\n  + {self.adapter / NEW}", output.getvalue())
        self.assertIn("+ [LongTermKey] Key, Rand, EDiv", output.getvalue())
        self.assertNotIn("\033[", output.getvalue())
        for value in (LTK, LINK, "578437695752307201"):
            self.assertNotIn(value, output.getvalue())
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.adapter / NEW).exists())

    def test_preview_marks_only_changed_and_missing_fields_across_transports(self):
        self.write_info(address=NEW, extra=(
            f"[LongTermKey]\nKey = {LTK}\nRand=12345\n[LinkKey]\nKey={LTK}\n"
        ))
        write_manifest(self.manifest, manifest(connection(), connection(kind="BR/EDR")))
        argv = ["bth-pairing-sync", str(self.manifest), "--storage-root", str(self.root)]
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output):
            self.assertEqual(main(), 0)
        text = output.getvalue()
        self.assertIn("To change: 1", text)
        self.assertIn("~ [LongTermKey] Rand\n  + [LongTermKey] EDiv", text)
        self.assertIn("~ [LinkKey] Key", text)
        self.assertNotIn("[LongTermKey] Key", text)
        self.assertNotIn("RENAME", text)
        for value in (LTK, LINK, "12345", "578437695752307201", "4660"):
            self.assertNotIn(value, text)

    def test_preview_colors_each_stream_independently_and_respects_opt_out(self):
        self.write_info()
        write_manifest(self.manifest, manifest(connection(), connection("Missing", OTHER)))
        argv = ["bth-pairing-sync", str(self.manifest), "--storage-root", str(self.root)]
        for term, no_color, flags, tty_out, tty_err, color_out, color_err in (
            ("xterm", "", [], True, False, True, False),
            ("xterm", "", [], False, True, False, True),
            ("dumb", "", [], True, True, False, False),
            ("xterm", "1", [], True, True, False, False),
            ("xterm", "", ["--no-color"], True, True, False, False),
        ):
            out, err = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", argv + flags), patch.dict(
                os.environ, TERM=term, NO_COLOR=no_color
            ), patch.object(out, "isatty", return_value=tty_out), patch.object(
                err, "isatty", return_value=tty_err
            ), redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(main(), 2)
            self.assertEqual("\033[" in out.getvalue(), color_out)
            self.assertEqual("\033[" in err.getvalue(), color_err)
            self.assertIn("ISSUE [not-found]", err.getvalue())
            self.assertIn("No changes applied.", err.getvalue())
            if color_out:
                self.assertIn(f"\033[1;31m{OLD}\033[0m", out.getvalue())
                self.assertIn(f"\033[1;32m{NEW}\033[0m", out.getvalue())
            self.assertNotIn(LTK, out.getvalue() + err.getvalue())

    def test_cli_apply_renames_without_rewriting_matching_info(self):
        source = self.write_info(extra=f"[LinkKey]\nKey={LINK}\n")
        original = source.stat().st_ino
        write_manifest(self.manifest, manifest(connection(kind="BR/EDR")))
        argv = ["bth-pairing-sync", str(self.manifest), "--storage-root", str(self.root), "--apply"]
        output = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(output), redirect_stderr(output), patch(
            "os.geteuid", return_value=0
        ), patch("subprocess.run") as run:
            self.assertEqual(main(), 0)
            run.assert_not_called()
        self.assertLess(output.getvalue().index("service is stopped"), output.getvalue().index("APPLIED"))
        self.assertIn("start it again", output.getvalue())
        target = self.adapter / NEW / "info"
        self.assertEqual(target.stat().st_ino, original)
        self.assertFalse(source.parent.exists())
        self.assertIn(f"APPLIED {target}", output.getvalue())
        self.assertNotIn("[LinkKey]", output.getvalue())
        self.assertNotIn(LINK, output.getvalue())

    def test_bredr_only_changes_link_key_at_unchanged_address(self):
        path = self.write_info(address=NEW, extra=(
            "SupportedTechnologies=LE;\n[LinkKey]\nKey=original\nType=4\nPINLength=0\n"
            "[LongTermKey]\nKey=other\n[IdentityResolvingKey]\nKey=other\n"
        ))
        original = path.read_bytes()
        self.assertEqual(self.apply(self.plan(connection(kind="BR/EDR"))), (path,))
        self.assertEqual(path.read_bytes(), original.replace(b"Key=original", b"Key=" + LINK.encode()))

    def test_ble_missing_section_uses_unmodified_full_range_integers(self):
        path = self.write_info(address=NEW, extra="[PeripheralLongTermKey]\nKey=preserve\n")
        original = path.read_bytes()
        item = connection()
        item["values"].update(erand=2**64 - 1, ediv=65535)
        self.apply(self.plan(item))
        self.assertEqual(path.read_bytes(), original + (
            f"\n[LongTermKey]\nKey={LTK}\nRand=18446744073709551615\nEDiv=65535\n"
        ).encode())

    def test_dual_mode_renames_once_preserves_siblings_and_is_idempotent(self):
        source = self.write_info("Dual", extra="[DeviceID]\nVendor=123\n")
        source.chmod(0o640)
        (source.parent / "ccc").write_bytes(b"keep")
        entries = [connection("Dual"), connection("Dual", kind="BR/EDR")]
        target = self.adapter / NEW / "info"
        self.assertEqual(self.apply(self.plan(*entries)), (target,))
        self.assertFalse(source.parent.exists())
        self.assertEqual((target.parent / "ccc").read_bytes(), b"keep")
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)
        self.assertIn(f"[LongTermKey]\nKey={LTK}\nRand=578437695752307201\nEDiv=4660", target.read_text())
        self.assertIn(f"[LinkKey]\nKey={LINK}", target.read_text())
        inode = target.stat().st_ino
        self.assertEqual(self.apply(self.plan(*entries)), ())
        self.assertEqual(target.stat().st_ino, inode)
        self.assertFalse(list(self.adapter.glob(".bth-sync-*")))

    @patch.dict(os.environ, NO_COLOR="")
    def test_nonroot_apply_relaunches_before_scan_and_returns_child_status(self):
        write_manifest(self.manifest, manifest(connection()))
        argv = ["bth-pairing-sync", "--apply", "--storage-root", "path with spaces", str(self.manifest)]
        with patch.object(sys, "argv", argv), patch("os.geteuid", return_value=1000), patch(
            "subprocess.run"
        ) as run, redirect_stderr(io.StringIO()), patch(
            "bluetooth_pairing_sync.sync.discover_devices", side_effect=AssertionError("early scan")
        ):
            run.return_value.returncode = 2
            self.assertEqual(main(), 2)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], [
                "sudo", "--", sys.executable, "-I", "-m", "bluetooth_pairing_sync",
                "--_sudo-relaunch", *argv[1:],
            ])

    @patch.dict(os.environ, NO_COLOR="1")
    def test_protected_preview_relaunches_frozen_binary_without_applying(self):
        write_manifest(self.manifest, manifest(connection()))
        argv = ["./sync", "--dry-run", str(self.manifest)]
        with patch.object(sys, "argv", argv), patch.object(sys, "frozen", True, create=True), patch(
            "os.geteuid", return_value=1000
        ), patch("bluetooth_pairing_sync.sync.discover_devices", side_effect=PermissionError), patch(
            "subprocess.run"
        ) as run, redirect_stderr(io.StringIO()):
            run.return_value.returncode = 0
            self.assertEqual(main(), 0)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], [
                "sudo", "--", sys.executable, "--no-color", "--_sudo-relaunch", *argv[1:],
            ])

    def test_no_repeat_authorization_when_elevation_failed_or_root_lacks_access(self):
        write_manifest(self.manifest, manifest(connection()))
        for uid, extra in ((1000, ["--_sudo-relaunch"]), (0, [])):
            argv = ["bth-pairing-sync", *extra, str(self.manifest)]
            with patch.object(sys, "argv", argv), patch("os.geteuid", return_value=uid), patch(
                "bluetooth_pairing_sync.sync.discover_devices", side_effect=PermissionError("denied")
            ), patch("subprocess.run") as run, redirect_stderr(io.StringIO()):
                self.assertEqual(main(), 1)
                run.assert_not_called()

    def test_invalid_and_empty_manifests_do_not_prompt(self):
        argv = ["bth-pairing-sync", "--apply", str(self.manifest)]
        with patch.object(sys, "argv", argv), patch("os.geteuid", return_value=1000), patch(
            "subprocess.run"
        ) as run, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.manifest.write_text("{}", encoding="utf-8")
            self.assertEqual(main(), 1)
            self.manifest.write_text('{"schema_version":1,"adapters":[]}', encoding="utf-8")
            self.assertEqual(main(), 0)
            run.assert_not_called()

    def test_missing_or_cancelled_sudo_leaves_storage_untouched(self):
        source = self.write_info()
        original = source.read_bytes()
        write_manifest(self.manifest, manifest(connection()))
        argv = ["bth-pairing-sync", str(self.manifest), "--storage-root", str(self.root), "--apply"]
        for failure, status in ((FileNotFoundError(), 1), (KeyboardInterrupt(), 130)):
            output = io.StringIO()
            with patch.object(sys, "argv", argv), patch("os.geteuid", return_value=1000), patch(
                "subprocess.run", side_effect=failure
            ), redirect_stderr(output):
                self.assertEqual(main(), status)
            self.assertIn("start it again", output.getvalue())
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse((self.adapter / NEW).exists())

    def test_unprivileged_library_call_cannot_write(self):
        source = self.write_info()
        plan = self.plan(connection())
        with patch("os.geteuid", return_value=1000), self.assertRaises(ApplyError):
            apply_plan(plan)
        self.assertTrue(source.exists())
        self.assertFalse(list(self.adapter.glob(".bth-sync-*")))

    def test_file_changed_after_preview_is_not_overwritten(self):
        source = self.write_info()
        plan = self.plan(connection())
        source.write_bytes(b"[General]\nName=Changed\n")
        with self.assertRaises(ApplyError):
            self.apply(plan)
        self.assertEqual(source.read_bytes(), b"[General]\nName=Changed\n")
        self.assertFalse((self.adapter / NEW).exists())

    def test_second_write_failure_restores_first_file_and_directory(self):
        first = self.write_info()
        second = self.write_info("Mouse", OTHER)
        originals = {path: path.read_bytes() for path in (first, second)}
        plan = self.plan(connection(), connection("Mouse", SECOND))
        replace = os.replace

        def fail_second_write(source, destination):
            if destination == second:
                raise OSError("injected second write failure")
            return replace(source, destination)

        with patch("bluetooth_pairing_sync.sync.os.replace", side_effect=fail_second_write):
            with self.assertRaisesRegex(ApplyError, "injected second write failure"):
                self.apply(plan)
        for path, original in originals.items():
            self.assertEqual(path.read_bytes(), original)
        self.assertEqual(set(self.adapter.iterdir()), {first.parent, second.parent})


if __name__ == "__main__":
    unittest.main()
