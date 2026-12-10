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

import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from qcs import cli
from qcs.config import load


class ConfigurationBoundaryTests(unittest.TestCase):
    def test_fifo_configuration_is_rejected_without_waiting_for_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            os.mkfifo(path)
            try:
                result = subprocess.run(
                    [sys.executable, "-c", "from qcs.config import load; import sys; load(sys.argv[1])", str(path)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1,
                )
            except subprocess.TimeoutExpired:
                self.fail("configuration reader blocked on a FIFO")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"regular", result.stderr.lower())

    def test_oversized_configuration_is_rejected_before_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text("#" + "x" * (2 * 1024 * 1024))
            with self.assertRaisesRegex((ValueError, OSError), "limit|large|size"):
                load(path)

    def test_failed_initialization_cleans_its_new_site(self):
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "new-site"
            with mock.patch("quantum_leap.files.write_new", side_effect=OSError("disk full")):
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    result = cli.main(["init", "--directory", str(destination)])
            self.assertEqual(result, 2)
            self.assertFalse(destination.exists(), "failed initialization left a partial site and blocked retry")
