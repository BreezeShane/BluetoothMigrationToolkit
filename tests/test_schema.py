# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Validate generated manifests against the bundled Schema v1 definition."""

import copy
import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from bluetooth_migration_toolkit.converter import convert_adapters
from bluetooth_migration_toolkit.manifest import build_manifest, write_manifest
from bluetooth_migration_toolkit.reg_parser import parse_registry

ROOT = (
    r"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet"
    r"\services\BTHPORT\Parameters\Keys"
)
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "manifest-v1.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

VALID_BASE = {
    "schema_version": 1,
    "adapters": [
        {
            "address": "AA:BB:CC:DD:EE:FF",
            "connections": [
                {
                    "name": "Headphones",
                    "address": "00:11:22:33:44:55",
                    "type": "BR/EDR",
                    "values": {"link_key": "A" * 32},
                },
                {
                    "name": None,
                    "address": "11:22:33:44:55:66",
                    "type": "BLE",
                    "values": {"ltk": "B" * 32, "erand": 1, "ediv": 2},
                },
            ],
        }
    ],
}


def _matches_type(value, kind):
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    if kind == "string":
        return isinstance(value, str)
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "null":
        return value is None
    raise AssertionError(f"Unsupported schema type: {kind}")


def _resolve(root, reference):
    if not reference.startswith("#/"):
        raise AssertionError(f"Unsupported reference: {reference}")
    target = root
    for part in reference[2:].split("/"):
        target = target[part.replace("~1", "/").replace("~0", "~")]
    return target


def _validate(instance, node, root, path="$"):
    if "$ref" in node:
        return _validate(instance, _resolve(root, node["$ref"]), root, path)

    if "oneOf" in node:
        matches = 0
        for sub in node["oneOf"]:
            try:
                _validate(instance, sub, root, path)
                matches += 1
            except ValueError:
                pass
        if matches != 1:
            raise ValueError(f"{path}: expected oneOf match, got {matches}")
        return

    if "const" in node and instance != node["const"]:
        raise ValueError(f"{path}: expected constant {node['const']!r}")

    if "type" in node:
        kinds = node["type"] if isinstance(node["type"], list) else [node["type"]]
        if not any(_matches_type(instance, kind) for kind in kinds):
            raise ValueError(f"{path}: unexpected type {type(instance).__name__}")

    if isinstance(instance, str):
        if "pattern" in node and not re.search(node["pattern"], instance):
            raise ValueError(f"{path}: pattern mismatch")
        if "minLength" in node and len(instance) < node["minLength"]:
            raise ValueError(f"{path}: shorter than minLength")
        if "maxLength" in node and len(instance) > node["maxLength"]:
            raise ValueError(f"{path}: longer than maxLength")

    if isinstance(instance, int) and not isinstance(instance, bool):
        if "minimum" in node and instance < node["minimum"]:
            raise ValueError(f"{path}: below minimum")
        if "maximum" in node and instance > node["maximum"]:
            raise ValueError(f"{path}: above maximum")

    if isinstance(instance, dict):
        for key in node.get("required", []):
            if key not in instance:
                raise ValueError(f"{path}: missing required {key}")
        properties = node.get("properties", {})
        if node.get("additionalProperties") is False:
            extra = set(instance) - set(properties)
            if extra:
                raise ValueError(f"{path}: unexpected properties {sorted(extra)}")
        for key, value in instance.items():
            if key in properties:
                _validate(value, properties[key], root, f"{path}.{key}")

    if isinstance(instance, list) and "items" in node:
        for index, value in enumerate(instance):
            _validate(value, node["items"], root, f"{path}[{index}]")


def validate_manifest(manifest):
    _validate(manifest, SCHEMA, SCHEMA)


class SchemaTests(unittest.TestCase):
    def test_valid_empty_and_full_manifests(self):
        validate_manifest({"schema_version": 1, "adapters": []})
        validate_manifest(copy.deepcopy(VALID_BASE))

    def test_converter_output_matches_schema(self):
        registry = "\n".join(
            [
                "Windows Registry Editor Version 5.00",
                "",
                f"[{ROOT}\\001122334455]",
                '"aabbccddeeff"=hex:' + ",".join(["00"] * 16),
                "",
                f"[{ROOT}\\001122334455\\112233445566]",
                '"LTK"=hex:' + ",".join(["A0"] * 16),
                '"ERand"=hex:01,02,03,04,05,06,07,08',
                '"EDIV"=dword:00001234',
            ]
        )
        manifest = build_manifest(
            convert_adapters(
                parse_registry(registry),
                {"aabbccddeeff": "Headphones", "11:22:33:44:55:66": "Keyboard"},
            )
        )
        validate_manifest(manifest)

    def test_written_manifest_file_matches_schema(self):
        manifest = copy.deepcopy(VALID_BASE)
        manifest["adapters"][0]["connections"][0]["name"] = "蓝牙耳机"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bluetooth-migration.json"
            write_manifest(path, manifest)
            raw = path.read_bytes()
            self.assertIn("蓝牙耳机".encode("utf-8"), raw)
            validate_manifest(json.loads(raw.decode("utf-8")))

    def test_invalid_manifests_are_rejected(self):
        def mutated(change):
            manifest = copy.deepcopy(VALID_BASE)
            change(manifest)
            return manifest

        def add_extra_root(m):
            m["extra"] = True

        def add_extra_adapter(m):
            m["adapters"][0]["extra"] = 1

        def add_extra_values(m):
            m["adapters"][0]["connections"][0]["values"]["extra"] = "x"

        def lowercase_adapter(m):
            m["adapters"][0]["address"] = "aa:bb:cc:dd:ee:ff"

        def lowercase_connection(m):
            m["adapters"][0]["connections"][0]["address"] = "aa:bb:cc:dd:ee:ff"

        def wrong_type(m):
            m["adapters"][0]["connections"][0]["type"] = "Classic"

        def change_key(connection, key, value):
            def change(m):
                m["adapters"][0]["connections"][connection]["values"][key] = value

            return change

        def drop_key(connection, key):
            def change(m):
                del m["adapters"][0]["connections"][connection]["values"][key]

            return change

        cases = {
            "wrong_version": lambda m: m.__setitem__("schema_version", 2),
            "extra_root_field": add_extra_root,
            "extra_adapter_field": add_extra_adapter,
            "extra_values_field": add_extra_values,
            "lowercase_adapter_address": lowercase_adapter,
            "lowercase_connection_address": lowercase_connection,
            "wrong_connection_type": wrong_type,
            "link_key_lowercase": change_key(0, "link_key", "a" * 32),
            "link_key_short": change_key(0, "link_key", "A" * 30),
            "link_key_long": change_key(0, "link_key", "A" * 34),
            "ltk_lowercase": change_key(1, "ltk", "b" * 32),
            "ltk_short": change_key(1, "ltk", "B" * 30),
            "ltk_long": change_key(1, "ltk", "B" * 34),
            "missing_erand": drop_key(1, "erand"),
            "missing_ediv": drop_key(1, "ediv"),
            "erand_string": change_key(1, "erand", "1"),
            "erand_negative": change_key(1, "erand", -1),
            "erand_bool": change_key(1, "erand", True),
            "erand_overflow": change_key(1, "erand", 2**64),
            "ediv_string": change_key(1, "ediv", "2"),
            "ediv_bool": change_key(1, "ediv", False),
            "ediv_overflow": change_key(1, "ediv", 2**16),
        }
        self.assertEqual(len(cases), 22)
        for name, change in cases.items():
            with self.subTest(variant=name):
                with self.assertRaises(ValueError):
                    validate_manifest(mutated(change))


if __name__ == "__main__":
    unittest.main()
