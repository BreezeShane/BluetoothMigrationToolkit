# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Exercise UAC with simulated Win32 calls, without launching any process."""

import ctypes
import io
import os
import subprocess
import sys
import unittest
from argparse import Namespace
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import bluetooth_migration_toolkit as app
from bluetooth_migration_toolkit import windows


class ElevationTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        directory = self.stack.enter_context(TemporaryDirectory(prefix="bth-uac-test-"))
        self.launcher = str(Path(directory) / "程序 Folder" / "bth-migrate.exe")
        self.argv = [self.launcher, "--pstools-path", "工具 Folder"]
        self.handle = 0x100000001 if ctypes.sizeof(ctypes.c_void_p) == 8 else 123
        self.code = 0
        self.report = "完成\n"
        self.report_path = None
        self.launch_info = {}
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        self.stack.enter_context(redirect_stdout(self.stdout))
        self.stack.enter_context(redirect_stderr(self.stderr))
        self.admin = self.stack.enter_context(
            patch.object(windows, "_is_admin", return_value=False)
        )
        self.stack.enter_context(patch.object(sys, "frozen", True, create=True))
        self.stack.enter_context(patch.object(sys, "executable", self.launcher))
        self.stack.enter_context(patch.object(sys, "argv", self.argv))
        self.shell = Mock()
        self.kernel = Mock()
        self.shell.ShellExecuteExW.side_effect = self.launch
        self.kernel.WaitForSingleObject.return_value = 0
        self.kernel.GetExitCodeProcess.side_effect = self.get_exit_code
        self.kernel.CloseHandle.return_value = 1
        self.load = self.stack.enter_context(
            patch.object(
                ctypes,
                "WinDLL",
                side_effect=lambda name, **kwargs: {
                    "shell32": self.shell, "kernel32": self.kernel
                }[name],
                create=True,
            )
        )
        self.last_error = self.stack.enter_context(
            patch.object(ctypes, "get_last_error", return_value=5, create=True)
        )
        elevation_command = windows._elevation_command

        def capture_command(frozen, executable, argv):
            self.report_path = Path(argv[-1])
            return elevation_command(frozen, executable, argv)

        self.stack.enter_context(
            patch.object(windows, "_elevation_command", side_effect=capture_command)
        )

    def launch(self, pointer):
        info = ctypes.cast(pointer, ctypes.POINTER(windows._ShellExecuteInfoW)).contents
        self.report_preexisting = self.report_path.exists()
        self.launch_info = {
            "verb": info.lpVerb,
            "file": info.lpFile,
            "parameters": info.lpParameters,
            "directory": info.lpDirectory,
            "mask": info.fMask,
        }
        info.hProcess = self.handle
        if self.report is not None:
            self.report_path.write_text(self.report, encoding="utf-8")
        return 1

    def get_exit_code(self, handle, pointer):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_uint32)).contents.value = self.code
        return 1

    def test_success_replays_unicode_output_and_cleans_up(self):
        self.assertEqual(windows.elevate_if_needed(), 0)
        self.assertEqual(self.stdout.getvalue(), "完成\n")
        self.assertEqual(self.stderr.getvalue(), "Requesting administrator privileges...\n")
        self.assertFalse(self.report_path.parent.exists())
        self.kernel.WaitForSingleObject.assert_called_once_with(self.handle, 0xFFFFFFFF)
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.assertEqual(self.launch_info["verb"], "runas")
        self.assertEqual(self.launch_info["file"], self.launcher)
        self.assertEqual(self.launch_info["directory"], os.getcwd())
        self.assertEqual(self.launch_info["mask"] & 0x140, 0x140)
        self.assertEqual(
            self.launch_info["parameters"],
            subprocess.list2cmdline(
                [*self.argv[1:], "--_elevation_report", str(self.report_path)]
            ),
        )
        self.assertTrue(self.report_preexisting)

    def test_report_color_follows_final_stream_and_opt_out(self):
        self.report = "EXPORT  |  Adapters: 1\n  + '键盘'\nSAVED  export.json\n"
        with patch.dict(os.environ, TERM="xterm", NO_COLOR=""), patch.object(
            self.stdout, "isatty", return_value=True
        ), patch("bth_console._enable_windows_color", return_value=True):
            self.assertEqual(windows.elevate_if_needed(), 0)
            self.assertIn("\033[1;32mSAVED\033[0m", self.stdout.getvalue())
            self.assertIn("'键盘'", self.stdout.getvalue())
            self.stdout.seek(0)
            self.stdout.truncate()
            self.assertEqual(windows.elevate_if_needed(no_color=True), 0)
            self.assertEqual(self.stdout.getvalue(), self.report)
        self.assertNotIn("\033[", self.stderr.getvalue())

    def test_report_file_is_created_before_elevation(self):
        self.report = None
        self.assertEqual(windows.elevate_if_needed(), 0)
        self.assertTrue(self.report_preexisting)
        self.assertFalse(self.report_path.parent.exists())

    def test_administrator_does_not_relaunch_even_with_child_guard(self):
        self.admin.return_value = True
        self.assertIsNone(windows.elevate_if_needed(allow_relaunch=False))
        self.load.assert_not_called()
        self.assertEqual(self.stderr.getvalue(), "")

    def test_child_guard_refuses_non_admin_without_another_prompt(self):
        with self.assertRaisesRegex(PermissionError, "Administrator privileges"):
            windows.elevate_if_needed(allow_relaunch=False)
        self.load.assert_not_called()
        self.assertEqual(self.stderr.getvalue(), "")

    def test_user_cancelled_authorization(self):
        self.shell.ShellExecuteExW.side_effect = None
        self.shell.ShellExecuteExW.return_value = 0
        self.last_error.return_value = 1223
        with self.assertRaisesRegex(PermissionError, "UAC request was cancelled"):
            windows.elevate_if_needed()
        self.kernel.WaitForSingleObject.assert_not_called()
        self.kernel.CloseHandle.assert_not_called()
        self.assertFalse(self.report_path.parent.exists())

    def test_launch_failure_is_not_reported_as_user_cancellation(self):
        self.shell.ShellExecuteExW.side_effect = None
        self.shell.ShellExecuteExW.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "Windows error 5"):
            windows.elevate_if_needed()
        self.kernel.GetExitCodeProcess.assert_not_called()
        self.kernel.CloseHandle.assert_not_called()
        self.assertFalse(self.report_path.parent.exists())

    def test_missing_process_handle_is_reported(self):
        self.handle = None
        with self.assertRaisesRegex(RuntimeError, "process handle"):
            windows.elevate_if_needed()
        self.kernel.WaitForSingleObject.assert_not_called()
        self.kernel.CloseHandle.assert_not_called()
        self.assertFalse(self.report_path.parent.exists())

    def test_process_api_load_failure_does_not_launch_a_child(self):
        def load_library(name, **kwargs):
            if name == "kernel32":
                raise OSError("kernel unavailable")
            return self.shell

        self.load.side_effect = load_library
        with self.assertRaisesRegex(OSError, "kernel unavailable"):
            windows.elevate_if_needed()
        self.shell.ShellExecuteExW.assert_not_called()
        self.assertFalse(self.report_path.parent.exists())

    def test_wait_failure_closes_process_handle(self):
        self.kernel.WaitForSingleObject.return_value = 0xFFFFFFFF
        with self.assertRaisesRegex(RuntimeError, "Could not wait"):
            windows.elevate_if_needed()
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.kernel.GetExitCodeProcess.assert_not_called()
        self.assertFalse(self.report_path.parent.exists())

    def test_exit_code_failure_closes_process_handle(self):
        self.kernel.GetExitCodeProcess.side_effect = None
        self.kernel.GetExitCodeProcess.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "exit code.*Windows error 5"):
            windows.elevate_if_needed()
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.assertFalse(self.report_path.parent.exists())

    def test_keyboard_interrupt_releases_process_handle(self):
        self.kernel.WaitForSingleObject.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            windows.elevate_if_needed()
        self.kernel.CloseHandle.assert_called_once_with(self.handle)
        self.assertFalse(self.report_path.parent.exists())

    def test_failure_exit_replays_report_on_stderr(self):
        self.code = 7
        self.report = "操作失败"
        self.assertEqual(windows.elevate_if_needed(), 7)
        self.assertEqual(self.stdout.getvalue(), "")
        self.assertTrue(self.stderr.getvalue().endswith("操作失败\n"))
        self.kernel.CloseHandle.assert_called_once_with(self.handle)

    def test_failure_without_report_still_reports_child_exit_code(self):
        self.code = 19
        self.report = None
        self.assertEqual(windows.elevate_if_needed(), 19)
        self.assertIn("elevated process exited with code 19", self.stderr.getvalue())
        self.assertEqual(self.stdout.getvalue(), "")
        self.assertFalse(self.report_path.parent.exists())

    def test_success_without_report_is_not_treated_as_failure(self):
        self.report = None
        self.assertEqual(windows.elevate_if_needed(), 0)
        self.assertEqual(self.stdout.getvalue(), "")
        self.assertNotIn("exited with code", self.stderr.getvalue())


class ElevationCommandTests(unittest.TestCase):
    def test_paths_with_spaces_unicode_and_trailing_separator(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / "程序 Folder"
            arguments = ["--pstools-path", "C:\\Tool Folder\\", 'a"b']
            for frozen, suffix in ((True, ".exe"), (False, ".exe"), (False, ".py")):
                launcher = str(base / ("launcher" + suffix))
                with self.subTest(frozen=frozen, suffix=suffix):
                    executable, parameters = windows._elevation_command(
                        frozen, "python.exe", [launcher, *arguments]
                    )
                    if frozen or suffix == ".exe":
                        expected_executable = (
                            "python.exe"
                            if frozen
                            else str(Path(launcher).resolve())
                        )
                        self.assertEqual(executable, expected_executable)
                        expected = arguments
                    else:
                        self.assertEqual(executable, "python.exe")
                        expected = [str(Path(launcher).resolve()), *arguments]
                    self.assertEqual(parameters, subprocess.list2cmdline(expected))


class ElevationCallerTests(unittest.TestCase):
    def test_parent_returns_child_exit_without_starting_collection_again(self):
        args = Namespace(pstools_path=None, no_color=False)
        for code in (0, 17):
            with self.subTest(code=code), patch.object(
                app, "elevate_if_needed", return_value=code
            ), patch.object(app, "find_psexec") as collect:
                self.assertEqual(app._run(args, allow_relaunch=True), code)
                collect.assert_not_called()

    def test_cancelled_uac_returns_cli_error_without_collecting(self):
        args = Namespace(pstools_path=None, no_color=False)
        shell = Mock()
        shell.ShellExecuteExW.return_value = 0
        kernel = Mock()

        def load_library(name, **kwargs):
            return {"shell32": shell, "kernel32": kernel}[name]

        stderr = io.StringIO()
        with patch.object(windows, "_is_admin", return_value=False), patch.object(
            windows.ctypes, "WinDLL", side_effect=load_library, create=True
        ), patch.object(
            windows.ctypes, "get_last_error", return_value=1223, create=True
        ), patch.object(
            windows.sys, "argv", ["bth-migrate"]
        ), patch.object(
            windows.sys, "frozen", False, create=True
        ), patch.object(app, "find_psexec") as find_psexec, patch.object(
            app, "query_names"
        ) as query_names, patch.object(
            app, "export_registry_keys"
        ) as export_keys, redirect_stderr(stderr):
            self.assertEqual(app._run(args, allow_relaunch=True), 1)
        find_psexec.assert_not_called()
        query_names.assert_not_called()
        export_keys.assert_not_called()
        self.assertIn("Administrator privileges are required", stderr.getvalue())
        self.assertIn("UAC request was cancelled", stderr.getvalue())

    def test_elevation_errors_are_cli_errors_and_interrupt_is_130(self):
        args = Namespace(pstools_path=None, no_color=False)
        for error, code in ((PermissionError("cancelled"), 1), (KeyboardInterrupt(), 130)):
            with self.subTest(error=type(error)), patch.object(
                app, "elevate_if_needed", side_effect=error
            ), patch.object(app, "find_psexec") as collect:
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    self.assertEqual(app._run(args, allow_relaunch=True), code)
                collect.assert_not_called()
                if code == 1:
                    self.assertIn("bth-migrate: cancelled", stderr.getvalue())

    def test_elevated_child_redirects_both_streams_and_disables_relaunch(self):
        with TemporaryDirectory() as directory:
            report = Path(directory) / "child output.txt"

            def child(args, allow_relaunch):
                self.assertFalse(allow_relaunch)
                print("完成")
                print("warning", file=sys.stderr)
                return 9

            with patch.object(sys, "platform", "win32"), patch.object(
                sys, "argv", ["bth-migrate", "--_elevation_report", str(report)]
            ), patch.object(app, "_run", side_effect=child):
                self.assertEqual(app.main(), 9)
            self.assertEqual(report.read_text(encoding="utf-8"), "完成\nwarning\n")

    def test_unwritable_child_report_does_not_start_collection(self):
        with TemporaryDirectory() as directory:
            report = Path(directory) / "absent" / "child.txt"
            with patch.object(sys, "platform", "win32"), patch.object(
                sys, "argv", ["bth-migrate", "--_elevation_report", str(report)]
            ), patch.object(app, "_run") as run:
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    self.assertEqual(app.main(), 1)
                run.assert_not_called()
                self.assertIn("bth-migrate:", stderr.getvalue())

    def test_help_and_version_do_not_request_elevation(self):
        for flag in ("--help", "--version"):
            with self.subTest(flag=flag), patch.object(sys, "platform", "win32"), patch.object(
                sys, "argv", ["bth-migrate", flag]
            ), patch.object(app, "elevate_if_needed") as elevate:
                stdout = io.StringIO()
                with redirect_stdout(stdout), self.assertRaises(SystemExit) as result:
                    app.main()
                self.assertEqual(result.exception.code, 0)
                self.assertIn("bth-migrate", stdout.getvalue())
                elevate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
