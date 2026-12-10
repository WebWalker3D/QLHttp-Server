# SPDX-License-Identifier: CPAL-1.0
#
# The contents of this file are subject to the Common Public Attribution License Version 1.0
# (the "License"); you may not use this file except in compliance with the License. You may
# obtain a copy of the License at https://opensource.org/license/CPAL-1.0.
# Software distributed under the License is distributed on an "AS IS" basis, WITHOUT WARRANTY
# OF ANY KIND, either express or implied. See the License for rights and limitations.
# The Original Code is Quantum Content Server.
# The Original Developer is the Initial Developer.
# The Initial Developer of the Original Code is Blaine Bouvier. All portions of the code
# written by Blaine Bouvier are Copyright (c) 2026 Blaine Bouvier. All Rights Reserved.
# Contributor: none designated in this notice.

"""Inventory and verify a self-contained QCS distribution.

The manifest detects corruption relative to a trusted manifest. It is not a
publisher signature: changing both a file and its manifest requires an external
trusted checksum/signature to detect.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys

SCHEMA = "qcs-bundle-v1"
MANIFEST = "manifest.json"


def bundle_root() -> Path | None:
    """Locate the frozen distribution independently of cwd or environment."""
    if not getattr(sys, "frozen", False):
        return None
    executable = Path(sys.executable).resolve()
    for parent in executable.parents:
        if (parent / MANIFEST).is_file() and (parent / "bin" / "qcs").is_file():
            return parent
    return None


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
            raise ValueError(f"nonregular bundle file: {path.name}")
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _inventory(root: Path) -> list[dict]:
    entries = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in sorted(dirs + files):
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if relative == MANIFEST:
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                target = os.readlink(path)
                if os.path.isabs(target):
                    raise ValueError(f"absolute bundle symlink: {relative}")
                try:
                    resolved = path.resolve(strict=True)
                except (OSError, RuntimeError) as error:
                    raise ValueError(f"invalid bundle symlink: {relative}") from error
                if not resolved.is_relative_to(root):
                    raise ValueError(f"bundle symlink escapes root: {relative}")
                entries.append({"path": relative, "type": "symlink", "target": target})
            elif stat.S_ISREG(info.st_mode):
                entries.append({"path": relative, "type": "file", "size": info.st_size,
                                "mode": stat.S_IMODE(info.st_mode), "sha256": _hash_file(path)})
            elif stat.S_ISDIR(info.st_mode):
                entries.append({"path": relative, "type": "directory", "mode": stat.S_IMODE(info.st_mode)})
            else:
                raise ValueError(f"nonregular bundle entry: {relative}")
    return sorted(entries, key=lambda entry: entry["path"])


def write_manifest(root, metadata: dict) -> dict:
    """Seal the completed build; consumers must trust this manifest separately."""
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("bundle root must be a directory")
    manifest = root / MANIFEST
    if manifest.is_symlink():
        raise ValueError("manifest cannot be a symlink")
    value = {**metadata, "schema": SCHEMA, "files": _inventory(root)}
    manifest.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return value


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate manifest key: {key}")
        value[key] = item
    return value


def verify_bundle(root) -> dict:
    """Verify all files, modes and internal symlinks; reject missing/extra data."""
    root = Path(root).resolve(strict=True)
    manifest = root / MANIFEST
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("bundle manifest must be a regular file")
    if manifest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("bundle manifest exceeds size bound")
    try:
        value = json.loads(manifest.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid bundle manifest JSON") from error
    if not isinstance(value, dict) or value.get("schema") != SCHEMA or not isinstance(value.get("files"), list):
        raise ValueError("unsupported bundle manifest")
    expected = {}
    for entry in value["files"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("invalid bundle manifest entry")
        path = entry["path"]
        canonical = PurePosixPath(path)
        if (not path or canonical.is_absolute() or ".." in canonical.parts
                or str(canonical) != path or "\\" in path or "\0" in path or path == MANIFEST):
            raise ValueError("unsafe bundle manifest path")
        if path in expected:
            raise ValueError(f"duplicate bundle path: {path}")
        expected[path] = entry
    actual = {entry["path"]: entry for entry in _inventory(root)}
    missing, extra = sorted(expected.keys() - actual.keys()), sorted(actual.keys() - expected.keys())
    if missing:
        raise ValueError(f"missing bundle file: {missing[0]}")
    if extra:
        raise ValueError(f"unexpected bundle file: {extra[0]}")
    for path in sorted(expected):
        if expected[path] != actual[path]:
            raise ValueError(f"bundle file content, mode or metadata mismatch: {path}")
    return value
