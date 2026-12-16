# SPDX-FileCopyrightText: 2025-2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Schema v1 manifest assembly and atomic exclusive file creation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable


def build_manifest(adapters: Iterable[dict]) -> dict:
    """Wrap already-converted adapter entries in a Schema v1 document."""
    return {"schema_version": 1, "adapters": list(adapters)}


def write_manifest(path: Path, manifest: dict) -> None:
    """Create a new file only after the complete manifest can be encoded."""
    content = (json.dumps(manifest, ensure_ascii=False, indent=4) + "\n").encode("utf-8")
    stream = path.open("xb")
    try:
        with stream:
            stream.write(content)
    except (OSError, KeyboardInterrupt):
        path.unlink(missing_ok=True)
        raise
