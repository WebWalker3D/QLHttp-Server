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

"""Regression tests for verified PHP source inputs and runtime portability."""
import importlib.util
import io
from pathlib import Path
import tarfile
import tempfile
import unittest


class PhpSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        script = Path(__file__).resolve().parents[1] / "scripts/build_php.py"
        spec = importlib.util.spec_from_file_location("qcs_php_builder", script)
        self.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)

    def archive(self, name):
        path = self.root / "source.tar.xz"
        with tarfile.open(path, "w:xz") as archive:
            item = tarfile.TarInfo(name)
            item.size = 4
            archive.addfile(item, io.BytesIO(b"test"))
        return path

    def test_wrong_source_hash_is_rejected_before_extraction(self):
        archive = self.archive("php-8.4.27/configure")
        destination = self.root / "extract"
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.builder.extract_verified(archive, destination, "8.4.27", "0" * 64)
        self.assertFalse(destination.exists())

    def test_source_path_cannot_escape_extraction_root(self):
        archive = self.archive("php-8.4.27/../../escaped")
        with self.assertRaises(ValueError):
            self.builder.extract_verified(archive, self.root / "extract", "8.4.27",
                                          self.builder.sha256(archive))
        self.assertFalse((self.root / "escaped").exists())

    def test_verified_source_extracts_under_expected_version(self):
        archive = self.archive("php-8.4.27/configure")
        source = self.builder.extract_verified(archive, self.root / "extract", "8.4.27",
                                              self.builder.sha256(archive))
        self.assertEqual((source / "configure").read_bytes(), b"test")

    def test_php_portability_probe_rejects_system_timezone_database(self):
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.builder.validate_runtime({"version": "8.4.27",
                                           "timezone_database": "0.system",
                                           "modules": ["date"]}, "8.4.27")

    def test_php_portability_probe_requires_expected_version(self):
        with self.assertRaisesRegex(ValueError, "version"):
            self.builder.validate_runtime({"version": "8.3.0",
                                           "timezone_database": "2026.6",
                                           "modules": ["date"]}, "8.4.27")
