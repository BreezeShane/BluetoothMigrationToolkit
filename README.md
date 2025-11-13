# Bluetooth Migration Toolkit

A comprehensive toolkit for exporting Bluetooth device information from Windows systems and converting the data for use on Linux systems.

## Overview

This project consists of two main components:

1. **Exporter** - Extracts Bluetooth device information from Windows registry
2. **Migrator** - Converts Windows-formatted Bluetooth keys to Linux-compatible format

## Features

- **Windows Bluetooth Info Export**: Automatically extracts Bluetooth device names, MAC addresses, and connection details
- **Registry Parser**: Parses Windows registry exports containing Bluetooth key information
- **Format Conversion**: Converts Windows-specific Bluetooth key formats to Linux-compatible formats
- **MAC Address Mapping**: Creates device name to MAC address mappings for easy identification

## Project Structure

```shell
BluetoothMigrationToolkit
├── exporter
│   ├── bth_exporter.py
│   ├── config_manager.py
│   ├── config_template.ini
│   ├── exporters.py
│   ├── __init__.py
│   └── privilege_checker.py
├── LICENSE
├── migrator
│   ├── bth_migrator.py
│   ├── converter.py
│   ├── data_classes.py
│   ├── __init__.py
│   ├── pyproject.toml
│   ├── reg_parser.py
│   └── uv.lock
├── project_version.py
└── README.md

3 directories, 16 files
```

## Prerequisites

For end users, if using pre-built executables, no Python installation or dependencies are required. Just simply download the executable files for your platform from the [Releases](https://github.com/BreezeShane/BluetoothMigrationToolkit/releases) page.

### For Exporter (Windows)

- Windows operating system
- Administrator privileges
- PowerShell access
- [PsTools](https://learn.microsoft.com/en-us/sysinternals/downloads/pstools) installed

### For Migrator (Cross-platform)

- Python 3.13 or higher
- Dependencies listed in `pyproject.toml`

## Security Notes (Important)

- This tool requires **administrator privileges** to access Bluetooth registry keys.
- **Bluetooth keys are sensitive security material**, please handle exported files carefully.
- Ensure proper file permissions on exported data.
- Delete temporary files after migration is completed.

## Quick Start with Packaged Executables

First, go to the [Releases](https://github.com/BreezeShane/BluetoothMigrationToolkit/releases) page of this project. Then download the latest version of the executables for your platform.

### Method 1: Simple Double-Click (Recommended)

1. Download the release package
2. Put the `PSTools` directory into the same directory as `bth_export.exe`
3. Right-click `bth_export.exe` and then click "Run as administrator"
4. The program runs automatically with default settings

### Method 2: Custom Configuration

If you prefer different paths:

1. Edit `config.ini` (created automatically on first run)
2. Set your preferred directories
3. Run as administrator

### Method 3: Run in Command Line

```shell
bth_export.exe -d C:\ExportPath -P C:\Tools\PSTools
```

**Note** - Command line arguments override config file settings. The override rules follow the priority below:

### Configuration Priority

1. Command line arguments (highest priority)
2. `config.ini` file settings
3. Default values (lowest priority)

**Example showing priority**:

```shell
# This will use export_dir from command line, other settings from config.ini
bth_export -d C:\CustomExport

# This will override multiple settings from config.ini
bth_export -d C:\CustomExport -P C:\CustomTools\PSTools
```

## Running the Python Scripts

### Step 1: Export Bluetooth Information from Windows

Run the exporter with administrator privileges:

```shell
# Current path: Project Root Dir
python -m exporter.bth_exporter
```

**Configuration Options**:

- `-d, --export-dir`: Output directory (default: current directory)
- `-P, --pstools-path`: Path to PsTools directory
- `-M, --mac-out`: Output filename for MAC mappings (default: `mac_list.txt`)
- `-D, --dev-out`: Output filename for device details (default: `bth_devs.txt`)

**Example**:

```shell
# Current path: Project Root Dir
python -m exporter.bth_exporter -d C:\BluetoothExport -P C:\Tools\PSTools
```

This generates two files:

- `mac_list.txt`: Device name to MAC address mappings
- `bth_devs.txt`: Bluetooth connection registry data

### Step 2: Convert for Linux Usage

> **Dependencies**
>
> - `chardet>=5.2.0`: Character encoding detection
>

First install dependencies for the migrator:

```bash
# Current path: Project Root Dir
cd migrator
uv sync
# uv sync --index-url https://pypi.tuna.tsinghua.edu.cn/simple # You might need mirror site.
```

And then use the migrator to convert the exported data:

```shell
# Current path: Project Root Dir
python -m migrator.bth_migrator --reg path/to/bth_devs.txt --map path/to/mac_list.txt
```

The converter will:

- Parse Windows registry format
- Convert MAC addresses to standard format
- Transform link keys and LTK values
- Output Linux-compatible Bluetooth key data

## Building from Source

> **Dependencies**
>
> - `chardet>=5.2.0`: Character encoding detection
>

If you want to build executable files from source, this project supports packaging with PyInstaller.

```shell
# Current path: Project Root Dir
pip install pyinstaller
pyinstaller --onefile exporter/bth_exporter.py
pyinstaller --onefile migrator/bth_migrator.py
```

After building, the executable files will be located in the respective `dist` directories.

## Output Format

The migrator produces structured output including:

- **Local adapter MAC address**
- **BR/EDR connections** with converted link keys
- **BLE connections** with converted LTK, ERand, and EDIV values

## Troubleshooting

### Common Issues

1. **Permission Errors**: Run exporter as Administrator
2. **PsTools Not Found**: Download and specify correct path to PsTools directory
3. **Encoding Issues**: The tool automatically detects and handles file encodings
4. **Invalid MAC Addresses**: Ensure Bluetooth devices are properly paired in Windows

### Error Messages

- **"Administrator privileges required"**: Run the exporter as Administrator
- **"Windows operating system required"**: Exporter only works on Windows
- **"PsExec.exe not found"**: Download and configure PsTools path

## License

This project is licensed under the MIT License - see the LICENSE file for details.
