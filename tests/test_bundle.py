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

"""Executable bundle integrity and launcher regression tests."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from qcs.bundle import bundle_root, verify_bundle, write_manifest


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "bundle"
        (self.root / "bin").mkdir(parents=True)
        self.program = self.root / "bin" / "qcs"
        self.program.write_bytes(b"original executable")
        self.program.chmod(0o755)

    def seal(self):
        return write_manifest(self.root, {"version": "0.2.0", "platform": "linux-x86_64"})

    def test_manifest_verifies_content_and_executable_mode(self):
        self.seal()
        self.assertEqual(verify_bundle(self.root)["version"], "0.2.0")
        self.program.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "mode|changed|mismatch"):
            verify_bundle(self.root)

    def test_changed_content_missing_and_extra_files_fail(self):
        self.seal()
        self.program.write_bytes(b"tampered executable")
        with self.assertRaises(ValueError):
            verify_bundle(self.root)
        self.program.write_bytes(b"original executable")
        self.program.unlink()
        with self.assertRaises(ValueError):
            verify_bundle(self.root)
        self.program.write_bytes(b"original executable")
        self.program.chmod(0o755)
        (self.root / "unexpected.txt").write_text("extra")
        with self.assertRaises(ValueError):
            verify_bundle(self.root)

    def test_internal_symlink_is_recorded_and_escape_is_rejected(self):
        (self.root / "bin" / "alias").symlink_to("qcs")
        self.seal()
        verify_bundle(self.root)
        (self.root / "bin" / "alias").unlink()
        (self.root / "bin" / "alias").symlink_to("../../outside")
        with self.assertRaises(ValueError):
            verify_bundle(self.root)

    def test_symlinked_manifest_and_malformed_paths_are_rejected(self):
        self.seal()
        manifest = self.root / "manifest.json"
        data = json.loads(manifest.read_text())
        data["files"][0]["path"] = "../outside"
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            verify_bundle(self.root)
        self.seal()
        original = manifest.read_bytes()
        manifest.unlink()
        outside = self.root.parent / "external-manifest.json"
        outside.write_bytes(original)
        manifest.symlink_to(outside)
        with self.assertRaises(ValueError):
            verify_bundle(self.root)

    def test_duplicate_manifest_paths_are_rejected(self):
        self.seal()
        manifest = self.root / "manifest.json"
        data = json.loads(manifest.read_text())
        data["files"].append(data["files"][0])
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            verify_bundle(self.root)

    def test_fifo_is_rejected_without_reading(self):
        os.mkfifo(self.root / "fifo")
        with self.assertRaises(ValueError):
            self.seal()

    def test_frozen_root_is_derived_from_executable_not_working_directory(self):
        executable = self.root / "lib" / "qcs" / "qcs-core"
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b"binary")
        self.seal()
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(executable)):
            self.assertEqual(bundle_root(), self.root)
        with patch.object(sys, "frozen", False, create=True):
            self.assertIsNone(bundle_root())


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "bundle with spaces"
        for name in ("bin", "lib/qcs", "runtimes/php/bin", "runtimes/php/extensions", "runtimes/php/ini-scan", "runtimes/node/bin", "runtimes/lib"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        script = Path(__file__).resolve().parents[1] / "scripts" / "build_bundle.py"
        spec = importlib.util.spec_from_file_location("qcs_bundle_builder", script)
        self.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)
        self.builder.write_launchers(self.root)

    def executable(self, name, text):
        file = self.root / name
        file.write_text(text)
        file.chmod(0o755)

    def test_php_launcher_preserves_custom_ini_and_overrides_extension_dir(self):
        self.executable("runtimes/php/bin/php-cgi.real", "#!/bin/sh\nprintf '%s\\n' \"$@\"\nprintf 'LIB=%s\\n' \"$LD_LIBRARY_PATH\"\n")
        run = subprocess.run([str(self.root / "runtimes/php/bin/php-cgi"), "-c", "/custom site/php.ini", "-d", "display_errors=0"], env={"PATH": "/does-not-exist"}, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        self.assertIn("/custom site/php.ini", lines)
        self.assertEqual(lines[-3:], ["-d", "extension_dir=" + str(self.root / "runtimes/php/extensions"), "LIB=" + str(self.root / "runtimes/lib")])

    def test_qcs_launcher_uses_frozen_binary_without_path_python(self):
        self.executable("lib/qcs/qcs-core", "#!/bin/sh\nprintf '%s|%s' \"$QCS_BUNDLE_ROOT\" \"$1\"\n")
        run = subprocess.run([str(self.root / "bin/qcs"), "--version"], env={"PATH": "/does-not-exist"}, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, str(self.root) + "|--version")

    def test_supplied_runtime_licenses_resolve_split_library_names(self):
        supplied = Path(self.temp.name) / "supplied"
        for package in ("libicu74", "libicu76", "libxslt1.1"):
            notice = supplied / package / "copyright"
            notice.parent.mkdir(parents=True)
            notice.write_text(f"Copyright notice for {package}\n")

        licenses = object.__new__(self.builder.Licenses)
        licenses.root = self.root
        licenses.license_dirs = [supplied]
        for filename, package in (("libexslt.so.0", "libxslt1.1"),
                                  ("libicui18n.so.74", "libicu74"),
                                  ("libicuuc.so.76", "libicu76")):
            with self.subTest(library=filename):
                record = licenses._supplied_library_license(Path(filename))
                self.assertEqual(record["component"], package)
                self.assertEqual(record["licenses"], [f"licenses/debian/{package}/copyright"])

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"), "Linux C compiler required")
    def test_native_worker_limits_and_loader_environment(self):
        worker = self.root / "bin/qcs-worker"
        source = self.builder.REPOSITORY / "scripts/native/process_worker.c"
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-o", worker, source], check=True)
        probe = (
            "import json,os,resource; "
            "print(json.dumps([list(resource.getrlimit(limit)) for limit in "
            "(resource.RLIMIT_CPU, resource.RLIMIT_AS, resource.RLIMIT_CORE, resource.RLIMIT_NOFILE)])); "
            "print(json.dumps(dict(os.environ)))"
        )
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "MARKER": "retained",
               "_PYI_TEST": "remove", "LD_LIBRARY_PATH": "/unused",
               "LD_LIBRARY_PATH_ORIG": "/unused", "QCS_BUNDLE_ROOT": "/unused"}
        result = subprocess.run([worker, "5", "536870912", sys.executable, "-c", probe],
                                env=env, capture_output=True, text=True, check=True)
        limits, exported = map(json.loads, result.stdout.splitlines())
        self.assertEqual(limits, [[5, 5], [536870912, 536870912], [0, 0], [64, 64]])
        self.assertEqual(exported, {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "MARKER": "retained"})
        refused = subprocess.run([worker, "5", "-1", "/usr/bin/true"], env=env)
        self.assertNotEqual(refused.returncode, 0)
