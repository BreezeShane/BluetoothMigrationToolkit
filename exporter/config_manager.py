"""
    Definitions of Argument Parser & Configuration Manager.
"""
import os
import configparser
from pathlib import Path
from dataclasses import (
    dataclass,
    replace as dataclass_replace,
    fields as dataclass_fileds
)
from argparse import ArgumentParser

try:
    from project_version import __version__
except ImportError:
    __version__ = "dev"


@dataclass
class ExportingConfig:
    """ Exporting Config Dataclass """
    export_dir:   Path  = Path(os.getcwd())
    pstools_path: Path  = Path(os.getcwd()) / "PSTools"
    mac_out:      str   = "mac_list.txt"
    dev_out:      str   = "bth_devs.txt"


def parse_arguments():
    """ Definition of ArgumentParser. """
    parser = ArgumentParser(
        description="Automatic BTH Devices Info Exporter.",
        epilog=
        f'Bth-Exporter v{__version__} - https://github.com/BreezeShane/BluetoothMigrationToolkit'
        """
        This application depends on PsTools, which can be downloaded from:
         https://learn.microsoft.com/en-us/sysinternals/downloads/pstools or
         https://www.majorgeeks.com/files/details/microsoft_pstools.html
        """
    )
    parser.add_argument("-v", "--version", action="version", version=f"Bth-Exporter v{__version__}",
                        help="Show version information and exit")
    parser.add_argument(
        "-d", "--export-dir",
        dest="export_dir",
        type=Path,
        help="Directory to save exported files (default: current directory)."
    )
    parser.add_argument(
        "-P", "--pstools-path",
        dest="pstools_path",
        type=Path,
        help="Path to PsTools directory containing `PsExec.exe` "
        "(default: directory `PSTools` under current directory)."
    )
    parser.add_argument(
        "-M", "--mac-out",
        dest="mac_out",
        help="Output filename for device Name:MAC mappings."
    )
    parser.add_argument(
        "-D", "--dev-out",
        dest="dev_out",
        help="Output filename for Bluetooth device connection details."
    )

    return parser.parse_args()


class ConfigManager:
    """ Configuration Manager Definition. """
    def __init__(self):
        self.config_path = Path(os.getcwd()) / "config.ini"
        self.config = self.load_config()

    def load_config(self):
        """ Load configuration file. """
        if not self.config_path.exists():
            self.__create_default_config()
            return ExportingConfig()

        cfg_parser = configparser.ConfigParser()
        cfg_parser.read(self.config_path, encoding='utf-8')
        return ExportingConfig(
            export_dir   = Path(cfg_parser.get(
                "DEFAULT", "export_dir", fallback=ExportingConfig.export_dir)),
            pstools_path = Path(cfg_parser.get(
                "DEFAULT", "pstools_path", fallback=ExportingConfig.pstools_path)),
            mac_out      = cfg_parser.get(
                "DEFAULT", "mac_out", fallback=ExportingConfig.mac_out),
            dev_out      = cfg_parser.get(
                "DEFAULT", "dev_out", fallback=ExportingConfig.dev_out)
        )

    def override_config(self, args):
        """ Override configuration only with explicitly provided arguments. """
        overrides = {
            field.name: getattr(args, field.name)
            for field in dataclass_fileds(self.config)
            if getattr(args, field.name) is not None
        }
        if overrides:
            self.config = dataclass_replace(self.config, **overrides)

    def __create_default_config(self):
        """ Create default configuration file. """
        cfg_parser = configparser.ConfigParser()
        cfg_parser['DEFAULT'] = {
            'export_dir': str(ExportingConfig.export_dir),
            'pstools_path': str(ExportingConfig.pstools_path),
            'mac_out': ExportingConfig.mac_out,
            'dev_out': ExportingConfig.dev_out
        }
        with open(self.config_path, 'w', encoding='utf-8') as f:
            cfg_parser.write(f)
