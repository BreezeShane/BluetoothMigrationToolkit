<!--
SPDX-FileCopyrightText: 2025-2026 Breeze Shane
SPDX-License-Identifier: GPL-3.0-or-later
-->

# Bluetooth Migration Toolkit

Bluetooth Migration Toolkit lets you share Bluetooth pairings between Windows and Linux on a dual-boot computer. Both systems must use the same physical Bluetooth adapter. The two programs exchange a [Schema v1 manifest](#manifest-format).

| Step | Release archive | Program |
| --- | --- | --- |
| 1. [Export pairings on Windows](#windows-export) | `bth-migrate-Windows.zip` | [`bth-migrate.exe`](src/bluetooth_migration_toolkit/) |
| 2. [Sync existing devices on Linux](#linux-synchronization) | `bth-pairing-sync-Linux-x86_64.tar.gz` | [`bth-pairing-sync`](src/bluetooth_pairing_sync/) |

## Runtime requirements

**Neither release executable requires a separate installation of Python or uv.** Each archive includes the runtime and `LICENSE`. For source and build requirements, see [Development](#development).

### Windows

- Windows with Bluetooth support and a compatible version of [PsExec](https://learn.microsoft.com/sysinternals/downloads/psexec), available in [PsTools](https://learn.microsoft.com/sysinternals/downloads/pstools).
- Windows PowerShell with at least one working device name lookup method, either Plug and Play (PnP) or Windows Runtime (WinRT).
- Administrator privileges for the export. The program requests elevation through Windows UAC.
- Write access to the folder containing `bth-migrate.exe`.

The exporter checks for Windows without enforcing a minimum build number. On older releases and other Windows editions, the packaged executable also needs a compatible bundled runtime. If the executable cannot start, [running from source](#run-from-source) with a Python version supported by your system may be an option.

### Linux

- Linux with BlueZ. The release binary targets x86_64.
- An existing BlueZ pairing for each device you want to sync. `bth-pairing-sync` updates existing device configurations and cannot pair a new device for you.
- The same local adapter address on both systems. Remote device addresses may differ.
- Read access to the manifest. The command requests `sudo` if BlueZ denies read access or a regular user requests a write. If `sudo` is unavailable, run the command as root.

Both commands use color in supported terminals. Use `--no-color` or set `NO_COLOR=1` to disable it. Redirected output is plain text.

## Windows export

Extract the Windows archive. Download PsTools separately and extract it into a `PSTools` folder beside `bth-migrate.exe`. You can then run the executable from any working directory.

```powershell
bth-migrate.exe
```

No arguments and no configuration file are needed. When collection starts, Windows shows a UAC prompt unless the process is already elevated. The program:

1. Reads the device name/address mapping from Windows PowerShell and paired association endpoints.
2. Exports the BTHPORT pairing key tree with `PsExec.exe -s regedit /e`.
3. Parses BR/EDR link keys and BLE LTK/ERand/EDIV entries for every adapter in the export.
4. Writes `bluetooth-migration-YYYYMMDD-HHMMSS.json` beside the executable, never beside the current working directory. The timestamp is local time; if that name already exists, a `-1`, `-2`, ... suffix is added instead of overwriting it.

Choose a different PsTools folder with:

```powershell
bth-migrate.exe --pstools-path D:\Tools\PSTools
```

`PsExec.exe` is looked up in that folder (or the path may point directly to the executable). The default is `PSTools` beside the program. If PsTools is missing, the program exits with an explicit error and does not download it.

`--help` and `--version` work without Bluetooth hardware, administrator privileges or a UAC prompt.

The export summary groups devices by adapter and lists their addresses and transports. A dual-mode device counts as one device and two connections. `! Missing name` flags a device that Linux cannot match by name. The summary shows the saved file path and keeps pairing values private.

Copy the exported JSON file securely to Linux. **The manifest contains private pairing keys.** Keep it out of shared folders and version control, and delete the copies when you finish.

## Linux synchronization

### Preview the changes

Extract the Linux archive. In the examples, replace `manifest.json` with the path to the file you copied from Windows.

```shell
tar -xzf bth-pairing-sync-Linux-x86_64.tar.gz
./bth-pairing-sync manifest.json
```

The default action is a read-only preview, equivalent to `--dry-run`. Use `--help` to list the options or `-v` / `--version` to print the version. Neither requires a manifest or root access.

To inspect a trusted copy of the BlueZ storage tree, point `--storage-root` at the directory containing the adapter folders.

```shell
./bth-pairing-sync manifest.json --dry-run --storage-root ./bluez-copy
```

For each adapter in the manifest, the tool scans `/var/lib/bluetooth/<adapter-address>/<device-address>/info` and compares `[General].Name` with the Windows device name. It trims surrounding whitespace, normalizes Unicode and ignores case. It never matches devices across adapters.

Check each device block before applying. A unique name can still refer to the wrong device. For example, this keyboard needs a directory rename, a change to `Rand` and a new `EDiv` entry.

```text
RENAME + UPDATE  'Bluetooth Keyboard'  BLE
  - /var/lib/bluetooth/00:11:22:33:44:55/AA:BB:CC:DD:EE:FF
  + /var/lib/bluetooth/00:11:22:33:44:55/11:22:33:44:55:66
  ~ [LongTermKey] Rand
  + [LongTermKey] EDiv
```

Red `-` marks the old path, green `+` marks the new path or added fields, and yellow `~` marks modified fields. The preview omits unchanged fields and hides pairing values.

| Preview | Meaning |
| --- | --- |
| `RENAME` | Move the entire device directory to the address in the manifest, keeping its other files. |
| `UPDATE` | Change the listed fields in `info`. |
| `RENAME + UPDATE` | Apply both changes to the same device. |
| `UNCHANGED` | The address and pairing values already match. |
| `ISSUE` | Resolve the reported problem before applying. One unresolved issue blocks all writes. |

If you see `adapter-not-found`, check that Linux uses the same adapter as Windows. For `missing-name`, `not-found` or `ambiguous-name`, check the Windows name and the existing BlueZ pairings on that adapter. An `address-occupied` issue means another entry already uses the destination address. The tool will not merge or overwrite that directory.

### Apply the changes

**Stop Bluetooth manually before using `--apply`.** The tool does not check or control the service. A running BlueZ daemon can overwrite your changes. Stopping Bluetooth disconnects wireless peripherals, so have a non-Bluetooth input device ready.

1. Stop Bluetooth with `sudo systemctl stop bluetooth.service` on systemd or `sudo rc-service bluetooth stop` on OpenRC.
2. Run the command below with the same manifest and storage root you previewed. It scans again before writing.
3. Start Bluetooth again, even if the command fails. Use `sudo systemctl start bluetooth.service` or `sudo rc-service bluetooth start` as appropriate. Check that your devices reconnect.

```shell
./bth-pairing-sync manifest.json --apply
```

The manifest's `type` determines which fields change. The values are already converted by the Windows exporter. The Linux tool preserves unrelated `info` entries and combines both records for a dual-mode device into one file update.

| Type | Manifest field | BlueZ `info` field |
| --- | --- | --- |
| `BLE` | `ltk` | `[LongTermKey] Key` |
| `BLE` | `erand` | `[LongTermKey] Rand` |
| `BLE` | `ediv` | `[LongTermKey] EDiv` |
| `BR/EDR` | `link_key` | `[LinkKey] Key` |

`APPLIED` identifies each changed file. If a write fails, the tool attempts to restore the original files and directory names. Check any recovery errors before retrying. Treat retained backups as private pairing data. Running the preview again should report `UNCHANGED` for synchronized devices.

## Manifest format

The Windows exporter writes [Schema v1](schemas/manifest-v1.schema.json) JSON as UTF-8 with 4-space indentation and `snake_case` field names. The following example uses synthetic values.

```json
{
    "schema_version": 1,
    "adapters": [
        {
            "address": "00:11:22:33:44:55",
            "connections": [
                {
                    "name": "Bluetooth Headphones",
                    "address": "AA:BB:CC:DD:EE:FF",
                    "type": "BR/EDR",
                    "values": {
                        "link_key": "00112233445566778899AABBCCDDEEFF"
                    }
                },
                {
                    "name": "Bluetooth Keyboard",
                    "address": "11:22:33:44:55:66",
                    "type": "BLE",
                    "values": {
                        "ltk": "A0A1A2A3A4A5A6A7A8A9AAABACADAEAF",
                        "erand": 578437695752307201,
                        "ediv": 4660
                    }
                }
            ]
        }
    ]
}
```

Schema v1 conventions:

- `schema_version` is fixed at `1` and is independent of the program release version.
- Addresses are uppercase and colon-separated.
- Each adapter lists all of its connections in one `connections` array; a device using both transports appears once per transport.
- `name` is the device's friendly name, or `null` when no non-empty name was collected.
- BR/EDR `values` contain `link_key`: 32 uppercase hex digits (16 bytes).
- BLE `values` contain `ltk` (32 uppercase hex digits, 16 bytes), `erand` (unsigned 64-bit integer), and `ediv` (unsigned 16-bit integer).
- Converted values only; no registry version, registry paths, or raw export text are stored.
- There is no separate `devices` or `mac_mapping` section; the connection records carry the name/address relationship.

## Development

### Development environment

- **Python 3.9 or later** is the source requirement declared in [pyproject.toml](pyproject.toml). Choose an interpreter compatible with your operating system.
- **Python 3.14** is the default for local development and CI builds, pinned in [.python-version](.python-version). Release executables bundle the interpreter used to build them. Installing a different Python version locally does not change which systems can run a prebuilt executable.
- [uv](https://docs.astral.sh/uv/) manages the development environment. The project requires `>=0.13.8,<0.14.0`.

To use the same environment as CI, install uv and run the following from the repository root. uv can install the pinned Python version for you.

```shell
uv sync --locked
```

Run the unit tests on any platform:

```shell
uv run --locked python -m unittest discover -s tests -p "test_*.py"
```

### Run from source

On Windows, run `uv run bth-migrate` or `uv run python -m bluetooth_migration_toolkit`. The installed command writes beside its launcher (normally `.venv\Scripts\` on Windows). The `python -m` form writes beside the package's `__main__.py`.

On Linux, preview a manifest using either entry point. Both accept the [Linux synchronization](#linux-synchronization) options.

```shell
uv run bth-pairing-sync manifest.json --dry-run
uv run python -m bluetooth_pairing_sync manifest.json --dry-run
```

## Build

PyInstaller produces platform-specific executables. Build `bth-migrate` on Windows.

```powershell
uv sync --group build
uv run --group build pyinstaller --clean --noconfirm --onefile `
  --name bth-migrate `
  --add-data "src/bluetooth_migration_toolkit/devices.ps1;bluetooth_migration_toolkit" `
  --paths src --copy-metadata bth-migrate `
  src/bluetooth_migration_toolkit/__main__.py
```

The executable is written to `dist/bth-migrate.exe`.

Build `bth-pairing-sync` on Linux x86_64.

```shell
uv sync --locked --group build
uv run --locked --group build pyinstaller --clean --noconfirm --onefile \
  --name bth-pairing-sync --paths src --copy-metadata bth-migrate \
  src/bluetooth_pairing_sync/__main__.py
tar -czf bth-pairing-sync-Linux-x86_64.tar.gz LICENSE -C dist bth-pairing-sync
```

The Linux executable is written to `dist/bth-pairing-sync`.

## Future Plans

- [ ] **Remove the PsTools dependency** — Research Win32 APIs and ABI details to replace the current PsExec-based pairing export workflow.
- [ ] **Rewrite in a compiled language** — Plan a rewrite of the toolkit using a compiled language, with language selection and implementation details to be evaluated.

These are planned directions and are not implemented in the current release.

## License

Bluetooth Migration Toolkit is licensed under the GNU General Public License, version 3 or (at your option) any later version (`GPL-3.0-or-later`). See [LICENSE](LICENSE) for the full terms.
