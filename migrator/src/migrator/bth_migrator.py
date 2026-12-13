"""
    Main script to convert bluetooth keys from Windows to Linux.
"""

from argparse import ArgumentParser
from importlib.metadata import PackageNotFoundError, version

from migrator.converter import transform_bth_connection_credentials
from migrator.reg_parser import read_file, parse_bth_devices

try:
    __version__ = version("migrator")
except PackageNotFoundError:
    __version__ = "dev"

def main():
    """ Main process. """
    argparser = ArgumentParser(
        description='Migrate Bluetooth keys from Windows to Linux.',
        epilog=f'Bth-Migrator v{__version__} - https://github.com/BreezeShane/BluetoothMigrationToolkit'
    )
    argparser.add_argument(
        "-v", "--version",
        action="version",
        version=f"Bth-Migrator v{__version__}",
        help="Show version information and exit"
    )
    argparser.add_argument("--reg", required=True, help="The path to register file to parse.")
    argparser.add_argument("--map", required=True, help="The path to MAC mapping file to parse.")

    args = argparser.parse_args()

    reg_context = read_file(args.reg)
    mapping_context = read_file(args.map)

    bth_devices = parse_bth_devices(reg_context, mapping_context)
    bth_devices = transform_bth_connection_credentials(bth_devices)
    print(bth_devices)


if __name__ == "__main__":
    main()
