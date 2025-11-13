"""
    Defitions of bluetooth info exporters.
"""
import re
import json
import subprocess
from pathlib import Path

# _BLUETOOTH_PREFIXES = [
#     re.compile(r"BTHLE\\DEV_"),
#     re.compile(r"BTHENUM\\DEV_"),
#     re.compile(r"BTH\\DEV_"),
#     re.compile(r"BLUETOOTH\\DEV_"),
#     re.compile(r"SWD\\BLUETOOTH")
# ]

# def _is_bluetooth_device(instance_id):
#     return any(pattern.match(instance_id) for pattern in _BLUETOOTH_PREFIXES)

_MAC_PATTERN = re.compile(r'DEV_([0-9A-Fa-f]{12})')

def _is_bluetooth_device(instance_id):
    bluetooth_prefixes = [
        r"BTHLE\DEV_",
        r"BTHENUM\DEV_",
        r"BTH\DEV_",
        r"BLUETOOTH\DEV_",
        r"SWD\BLUETOOTH"
    ]
    return any(instance_id.startswith(prefix) for prefix in bluetooth_prefixes)

def get_bth_mac_name_list(dir_path: str, file_name: str):
    """ Get the list of bluetooth device formatted by `name:mac`. """
    dir_path = Path(dir_path)
    cmd = [
        "powershell", "-Command",
        "Get-PnpDevice -Class Bluetooth | Select-Object FriendlyName, InstanceId | ConvertTo-Json"
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30)

        if result.stderr:
            print(f"PowerShell warnings:\n{result.stderr}")

        devices = json.loads(result.stdout)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("PowerShell command timed out after 30 seconds.") from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError("Run powershell command failed.") from e
    except json.JSONDecodeError as e:
        raise RuntimeError("Failed to parse JSON.") from e
    except Exception as e:
        raise RuntimeError from e


    if isinstance(devices, dict):
        devices = [devices]

    device_count = 0
    name_mac_list = []

    for device in devices:
        name = device.get('FriendlyName', 'Unknown device')
        instance_id = device.get('InstanceId', '')

        if not _is_bluetooth_device(instance_id):
            continue

        # mac_match = re.search(r'DEV_([0-9A-Fa-f]{12})', instance_id)
        mac_match = _MAC_PATTERN.search(instance_id)
        if mac_match:
            mac_raw = mac_match.group(1).lower()
            # mac_formatted = ':'.join([mac_raw[i:i+2] for i in range(0, 12, 2)])

            # name_mac_list.append(f"{name}:{mac_formatted}")
            name_mac_list.append(f"{mac_raw}:{name}")
            device_count += 1
    try:
        with open(dir_path / file_name, "w", encoding="utf-8") as f:
            f.write("\n".join(name_mac_list))
    except PermissionError as e:
        raise PermissionError("Permission denied when writing file.") from e
    except OSError as e:
        raise OSError("Failed to write file.") from e

def get_bth_connections(pstools_root_path: str, dir_path: str, file_name: str):
    """ Get info of bluetooth connections. """
    pstools_root_path = Path(pstools_root_path)
    dir_path = Path(dir_path)
    psexec_path = pstools_root_path / "psexec.exe"
    file_path = dir_path / file_name

    if not pstools_root_path.exists():
        raise IOError(f"Directory `{pstools_root_path}` not found.")
    if not psexec_path.exists():
        raise IOError(f"`PsExec.exe` not found in `{psexec_path}`.")

    cmd = [
        str(psexec_path),
        "-si",
        "regedit",
        "/e",
        str(file_path),
        "HKEY_LOCAL_MACHINE\\SYSTEM\\CurrentControlSet\\services\\BTHPORT\\Parameters\\Keys"
    ]

    try:
        _result = subprocess.run(cmd, check=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("PsExec command timed out after 30 seconds.") from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError("Failed to run PsExec.") from e
