"""
    Automatic bluetooth devices info exporter.
"""
from exporter.privilege_checker import check_windows_platform, check_privileges
from exporter.config_manager import parse_arguments, ConfigManager
from exporter.exporters import get_bth_mac_name_list, get_bth_connections

def main():
    """ Main process flow. """
    try:
        args = parse_arguments()
        cfg_mgr = ConfigManager()
        cfg_mgr.override_config(args)

        check_windows_platform()
        check_privileges()

        cfg = cfg_mgr.config
        cfg.export_dir.mkdir(parents=True, exist_ok=True)

        print("Exporting Bluetooth device names and MAC addresses...")
        get_bth_mac_name_list(
            dir_path=cfg.export_dir,
            file_name=cfg.mac_out
        )

        print("Exporting Bluetooth connection details...")
        get_bth_connections(
            pstools_root_path=cfg.pstools_path,
            dir_path=cfg.export_dir,
            file_name=cfg.dev_out
        )

        print("Export completed successfully!")
    except KeyboardInterrupt as e:
        raise KeyboardInterrupt("Operation cancelled by user.") from e
    except Exception as e:
        raise RuntimeError(f"Some errors occurred: {e}") from e

if __name__ == "__main__":
    main()
