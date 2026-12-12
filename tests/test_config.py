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

import tempfile
from pathlib import Path
import unittest
from qcs.config import load

class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/"site").mkdir()
        (self.root/"keys").mkdir()
        (self.root/"keys"/"server.key").write_bytes(b"x"*32)
        (self.root/"keys"/"client.pub").write_bytes(b"p"*1952)
        self.cfg=self.root/"qcs.toml"
    def write(self,identity="keys/server.key",peer="keys/client.pub"):
        self.cfg.write_text(f"""[server]
root = "site"
identity = "{identity}"
peer = "{peer}"
authority = "example.ql:443"
service = "test/site"
scope_id = "0000000000000000000000000000000000000000000000000000000000000000"
""")
    def test_valid_explicit_config(self):
        self.write()
        result=load(self.cfg)
        self.assertEqual(result.profile.authority,"example.ql:443")
        self.assertEqual(result.port,49444)
        self.assertEqual(result.root,self.root/"site")
    def test_refuse_credential_inside_webroot(self):
        (self.root/"site"/"secrets.key").write_bytes(b"secret")
        self.write(identity="site/secrets.key")
        with self.assertRaisesRegex(ValueError,"outside"):load(self.cfg)
    def test_missing_scope_is_rejected(self):
        self.write()
        self.cfg.write_text(self.cfg.read_text().replace('scope_id = "0000000000000000000000000000000000000000000000000000000000000000"\n',''))
        with self.assertRaises(ValueError):load(self.cfg)
    def test_php_runtime_cannot_be_under_site_root(self):
        binary=self.root/"site"/"php-cgi"
        binary.write_bytes(b"not a real interpreter")
        binary.chmod(0o700)
        self.write()
        with self.cfg.open("a") as f:
            f.write('\n[handlers]\nphp_cgi = "site/php-cgi"\n')
        with self.assertRaisesRegex(ValueError,"outside"):load(self.cfg)
    def test_reject_unexpected_settings(self):
        self.write()
        with self.cfg.open("a") as f:f.write("magic = true\n")
        with self.assertRaises(ValueError):load(self.cfg)

    def test_wrong_types_are_configuration_errors(self):
        cases = (
            ('root = "site"', 'root = 1'),
            ('authority = "example.ql:443"', 'authority = 1'),
            ('service = "test/site"', 'service = false'),
            ('scope_id = "' + '0' * 64 + '"', 'scope_id = 42'),
        )
        for old, new in cases:
            with self.subTest(new=new):
                self.write()
                self.cfg.write_text(self.cfg.read_text().replace(old, new))
                with self.assertRaises(ValueError):
                    load(self.cfg)

    def test_invalid_index_lists_are_rejected(self):
        for value in ('"index.html"', '[""]', '["index.html", "index.html"]', '["a\\u0000b"]'):
            with self.subTest(value=value):
                self.write()
                with self.cfg.open("a") as f:
                    f.write("index = " + value + "\n")
                with self.assertRaises(ValueError):
                    load(self.cfg)

    def test_sections_must_be_tables(self):
        for prefix in ('handlers = []\n', 'handlers = false\n'):
            with self.subTest(prefix=prefix):
                self.write()
                self.cfg.write_text(prefix + self.cfg.read_text())
                with self.assertRaises(ValueError):
                    load(self.cfg)

    def test_handler_routes_are_canonical(self):
        for route in ('/cgi-bin/', '//cgi-bin', '/cgi%2Fbin', '/.private', '/cgi?x=1'):
            with self.subTest(route=route):
                self.write()
                with self.cfg.open("a") as f:
                    f.write(f'\n[handlers]\ncgi_dir = "{route}"\n')
                with self.assertRaises(ValueError):
                    load(self.cfg)

    def test_hybrid_suite_is_default_and_no_implicit_downgrade(self):
        self.write()
        self.assertEqual(load(self.cfg).crypto_suite, 2)
        for value in ('true', '0', '3', '"2"'):
            self.write()
            with self.cfg.open("a") as f:
                f.write(f'crypto_suite = {value}\n')
            with self.assertRaises(ValueError):
                load(self.cfg)

    def test_bound_configuration_is_passed_to_profile(self):
        self.write()
        with self.cfg.open("a") as f:
            f.write('max_active_requests = 2\nrequest_timeout_seconds = 4.5\n')
        result = load(self.cfg)
        self.assertEqual(result.profile.max_active, 2)
        self.assertEqual(result.profile.deadline_ms, 4500)

    def test_node_app_requires_runtime_and_stays_outside_webroot(self):
        executable = self.root / "node"
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o700)
        (self.root / "app.mjs").write_text("export default () => 'ok';\n")
        (self.root / "site" / "app.mjs").write_text("secret application source\n")
        for settings in ('node_app = "app.mjs"', 'node = "node"',
                         'node = "node"\nnode_app = "site/app.mjs"'):
            self.write()
            with self.cfg.open("a") as f:
                f.write('\n[handlers]\n' + settings + '\n')
            with self.assertRaises(ValueError):
                load(self.cfg)

    def test_explicit_node_configuration(self):
        executable = self.root / "node"
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o700)
        (self.root / "app.mjs").write_text("export default () => 'ok';\n")
        self.write()
        with self.cfg.open("a") as f:
            f.write('\n[handlers]\nnode = "node"\nnode_app = "app.mjs"\nnode_route = "/api"\ntimeout_seconds = 2\n')
        result = load(self.cfg)
        self.assertEqual(result.node, executable)
        self.assertEqual(result.node_route, "/api")
        self.assertEqual(result.handler_timeout, 2.0)

    def test_virtual_hosts_use_independent_site_settings(self):
        self.write()
        (self.root / "other").mkdir()
        with self.cfg.open("a") as f:
            f.write("""
[handlers]
cgi_dir = "/primary-cgi"

[[virtual_hosts]]
authority = "other.ql:443"
root = "other"
service = "other/site"
scope_id = "1111111111111111111111111111111111111111111111111111111111111111"
index = ["home.html"]
max_body_bytes = 4096

[virtual_hosts.handlers]
cgi_dir = "/other-cgi"
""")
        primary = load(self.cfg)
        (other,) = primary.virtual_hosts
        self.assertEqual((other.identity, other.peer, other.port), (primary.identity, primary.peer, primary.port))
        self.assertEqual((other.root, other.index, other.cgi_dir, other.profile.max_body),
                         (self.root / "other", ("home.html",), "/other-cgi", 4096))
        self.assertEqual(primary.cgi_dir, "/primary-cgi")

    def test_virtual_host_validation(self):
        (self.root / "site" / "nested").mkdir()
        (self.root / "other").mkdir()
        for authority, root, extra, error in (
            ("example.ql:443", "other", "", "duplicate"),
            ("other.ql:443", "site/nested", "", "disjoint"),
            ("other.ql:443", "keys", "", "outside the served document root"),
            ("other.ql:443", "other", "port = 1234", "shared listener"),
        ):
            with self.subTest(authority=authority, root=root, extra=extra):
                self.write()
                with self.cfg.open("a") as f:
                    f.write(f"""
[[virtual_hosts]]
authority = "{authority}"
root = "{root}"
service = "other/site"
scope_id = "1111111111111111111111111111111111111111111111111111111111111111"
{extra}
""")
                with self.assertRaisesRegex(ValueError, error):
                    load(self.cfg)

    def test_virtual_host_cannot_expose_another_sites_handler(self):
        self.write()
        (self.root / "other").mkdir()
        executable = self.root / "other" / "php-cgi"
        executable.touch(mode=0o700)
        with self.cfg.open("a") as f:
            f.write("""
[handlers]
php_cgi = "other/php-cgi"

[[virtual_hosts]]
authority = "other.ql:443"
root = "other"
service = "other/site"
scope_id = "1111111111111111111111111111111111111111111111111111111111111111"
""")
        with self.assertRaisesRegex(ValueError, "outside all document roots"):
            load(self.cfg)
