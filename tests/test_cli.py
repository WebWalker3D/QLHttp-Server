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
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from qcs import cli
from qcs.config import load


class CLITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / "project with spaces"

    def invoke(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def initialize(self):
        return self.invoke(["init", "--directory", str(self.project)])

    def test_init_creates_usable_distinct_pinned_configs(self):
        code, output, errors = self.initialize()
        self.assertEqual(code, 0, errors)
        server = load(self.project / "server.toml")
        client = load(self.project / "client.toml")
        self.assertEqual(server.profile, client.profile)
        self.assertEqual(server.crypto_suite, 2)
        self.assertEqual(server.identity.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(server.identity.read_bytes(), client.identity.read_bytes())
        _, server_key, client_peer = cli._transport(server)
        _, client_key, server_peer = cli._transport(client)
        self.assertEqual(server_peer.public_bytes_raw(), server_key.public_key().public_bytes_raw())
        self.assertEqual(client_peer.public_bytes_raw(), client_key.public_key().public_bytes_raw())
        self.assertEqual(json.loads(output)["created"], str(self.project))
        self.assertEqual(self.invoke(["check", "--config", str(self.project / "server.toml")])[0], 0)

    def test_init_never_overwrites_existing_project(self):
        self.project.mkdir()
        marker = self.project / "keep.txt"
        marker.write_text("keep me")
        code, _, error = self.initialize()
        self.assertEqual(code, 2)
        self.assertEqual(marker.read_text(), "keep me")
        self.assertIn("exists", error)

    def test_check_rejects_exposed_private_seed(self):
        self.initialize()
        config = load(self.project / "server.toml")
        config.identity.chmod(0o644)
        code, _, error = self.invoke(["check", "--config", str(self.project / "server.toml")])
        self.assertEqual(code, 2)
        self.assertIn("owner-only", error)

    def test_invalid_toml_type_returns_diagnostic_without_traceback(self):
        self.project.mkdir()
        cfg = self.project / "bad.toml"
        cfg.write_text("handlers = []\n[server]\n")
        code, _, error = self.invoke(["check", "--config", str(cfg)])
        self.assertEqual(code, 2)
        self.assertIn("TOML tables", error)

    def test_listener_recovers_after_bad_authenticated_session(self):
        class Connection:
            def __enter__(self): return self
            def __exit__(self, *args): return False
        fake = mock.Mock()
        fake.accept.side_effect = [Connection(), KeyboardInterrupt()]
        cfg = mock.Mock(timeout=2, crypto_suite=2, virtual_hosts=(), profile=mock.Mock(authority="demo.ql:443"))
        with mock.patch.object(cli, "serve_connection", side_effect=cli.ProtocolError("bad frame")):
            with contextlib.redirect_stderr(io.StringIO()) as log:
                cli._serve(fake, object(), object(), object(), cfg, object(), max_requests=1)
        self.assertEqual(fake.accept.call_count, 2)
        self.assertIn("bad frame", log.getvalue())
        self.assertEqual(fake.accept.call_args.kwargs["suite"], 2)

    def test_conflicting_method_and_invalid_headers_fail_before_connect(self):
        self.initialize()
        args = ["fetch", "--config", str(self.project / "client.toml"), "--host", "127.0.0.1"]
        for extra in (["--head", "--method", "POST"], ["--header", "host: evil"]):
            with self.subTest(extra=extra), mock.patch.object(cli, "_transport") as transport:
                code, _, _ = self.invoke(args + extra)
                self.assertEqual(code, 2)
                transport.assert_not_called()
