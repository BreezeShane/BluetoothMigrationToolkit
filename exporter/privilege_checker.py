"""
    Privilege Checker Definition.
"""
# import sys
import ctypes
import platform

__all__ = [
    "check_windows_platform",
    "check_privileges"
]

def _is_elevated():
    """ Check if current user is admin. """
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except RuntimeError:
        return False

def check_windows_platform():
    """ Check if running on Windows. """
    if platform.system() != "Windows":
        raise OSError(
            f"Windows operating system required. "
            f"Detected: {platform.system()}. "
            f"Reason: Core functionality depends on Windows PowerShell and PsTools."
        )

def check_privileges():
    """ Ensure script runs with admin privileges. """
    if not _is_elevated():
        raise PermissionError(
            "Administrator privileges required. Please run this script as administrator."
        )
    # if not _is_elevated():
    #     script = sys.argv[0]
    #     params = " ".join([f'"{arg}"' for arg in sys.argv[1:]])
    #     command_line = f'"{script}" {params}'

    #     ctypes.windll.shell32.ShellExecuteW(
    #         None,           # Parent window handle
    #         "runas",        # Operation: run as administrator
    #         sys.executable, # Executable file (Python interpreter)
    #         command_line,   # Current script file
    #         None,           # Working directory
    #         0               # Window display mode
    #     )
    #     sys.exit(0)  # Exit the non-elevated process
