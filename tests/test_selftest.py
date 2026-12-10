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

import os
from pathlib import Path
import shutil
import unittest

from qcs.selftest import run


class SelfTestTests(unittest.TestCase):
    def test_diagnostic_verifies_actual_encrypted_static_requests(self):
        result = run()
        self.assertTrue(result["ok"])
        self.assertEqual(result["crypto_suite"], 2)
        self.assertEqual(result["checks"], ["static", "head", "range", "conditional"])

    @unittest.skipUnless(os.environ.get("QCS_PHP_CGI"), "set QCS_PHP_CGI for real PHP diagnostic")
    def test_diagnostic_executes_real_php_over_qlhttp(self):
        result = run(php_cgi=Path(os.environ["QCS_PHP_CGI"]))
        self.assertTrue(result["ok"])
        self.assertIn("php", result["checks"])

    @unittest.skipUnless(shutil.which("node"), "Node executable unavailable")
    def test_diagnostic_executes_real_node_over_qlhttp(self):
        result = run(node=Path(shutil.which("node")))
        self.assertTrue(result["ok"])
        self.assertIn("node", result["checks"])
