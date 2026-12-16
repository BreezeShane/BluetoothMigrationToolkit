# SPDX-FileCopyrightText: 2026 Breeze Shane
# SPDX-License-Identifier: GPL-3.0-or-later

"""Read BlueZ names and patch selected values without reformatting info files."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterator, Optional


class InfoFileError(ValueError):
    """An info file cannot be safely parsed or updated."""


@dataclass(frozen=True)
class SectionChanges:
    """Names of the fields affected by a patch, safe to display."""

    section: str
    modified: tuple[str, ...]
    added: tuple[str, ...]


_HEADER = re.compile(r"\[([^\[\]]+)\]")


def _lines(content: bytes) -> list[str]:
    try:
        text = content.decode("utf-8")
    except UnicodeError:
        raise InfoFileError("Invalid UTF-8 in info file.") from None
    if "\x00" in text:
        raise InfoFileError("Unexpected NUL in info file.")
    return text.splitlines(keepends=True)


def _entries(lines: list[str]) -> Iterator[tuple[int, str, Optional[str]]]:
    """Yield line offsets and case-sensitive section/key names. Never log values."""
    section = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        if stripped.startswith("["):
            match = _HEADER.fullmatch(stripped)
            if not match:
                raise InfoFileError(f"Invalid section header at line {index + 1}.")
            section = match.group(1)
            yield index, section, None
        else:
            key, separator, _ = stripped.partition("=")
            if not section or not separator or not key:
                raise InfoFileError(f"Invalid entry at line {index + 1}.")
            yield index, section, key.rstrip()


def read_name(content: bytes) -> Optional[str]:
    lines = _lines(content)
    name = None
    for index, section, key in _entries(lines):
        if section == "General" and key == "Name":
            if name is not None:
                raise InfoFileError("Duplicate [General] Name.")
            name = lines[index].partition("=")[2].strip()
    return name or None


def update_info(
    content: bytes, updates: dict[str, dict[str, str]]
) -> tuple[bytes, tuple[SectionChanges, ...]]:
    """Return patched content and the field names changed by the same pass."""
    lines = _lines(content)
    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    sections: dict[str, int] = {}
    found: set[tuple[str, str]] = set()
    modified: set[tuple[str, str]] = set()
    for index, section, key in _entries(lines):
        if section not in updates:
            continue
        if key is None:
            if section in sections:
                raise InfoFileError(f"Duplicate [{section}] section.")
            sections[section] = index
        elif key in updates[section]:
            if (section, key) in found:
                raise InfoFileError(f"Duplicate [{section}] {key}.")
            found.add((section, key))
            line = lines[index]
            start = line.index("=") + 1
            while start < len(line) and line[start] in " \t":
                start += 1
            end = len(line.rstrip("\r\n"))
            value = updates[section][key]
            if line[start:end] != value:
                modified.add((section, key))
                lines[index] = line[:start] + value + line[end:]

    changes = []
    insertions = {}
    for section, fields in updates.items():
        changed = tuple(key for key in fields if (section, key) in modified)
        added = tuple(key for key in fields if (section, key) not in found)
        if changed or added:
            changes.append(SectionChanges(section, changed, added))
        if not added:
            continue
        missing = [f"{key}={fields[key]}{newline}" for key in added]
        if section in sections:
            insertions[sections[section]] = missing
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += newline
            if lines and lines[-1].strip():
                lines.append(newline)
            lines.append(f"[{section}]{newline}")
            lines.extend(missing)

    # Insert from bottom to top so existing header offsets remain valid.
    for index in sorted(insertions, reverse=True):
        if not lines[index].endswith("\n"):
            lines[index] += newline
        lines[index + 1:index + 1] = insertions[index]
    if not changes:
        return content, ()
    return "".join(lines).encode("utf-8"), tuple(changes)
