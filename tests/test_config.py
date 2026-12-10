# SPDX-License-Identifier: CPAL-1.0
# Quantum Content Server — Copyright (c) 2026 Blaine Bouvier.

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
