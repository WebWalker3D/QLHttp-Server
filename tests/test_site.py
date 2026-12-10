# SPDX-License-Identifier: CPAL-1.0
# Quantum Content Server — Copyright (c) 2026 Blaine Bouvier.

import os
from pathlib import Path
import tempfile
import unittest
from qcs.site import Site
from qcs import protocol as p

class SiteTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"index.html").write_bytes(b"<h1>site</h1>")
        (self.root/"app.js").write_bytes(b"console.log('QL')")
        (self.root/"secret.php").write_bytes(b"<?php echo 'SECRET'; ?>")
        (self.root/".env").write_text("TOKEN=secret")
        self.site=Site(self.root)
    def test_index_get_head_and_mime(self):
        result=self.site.read("/")
        self.assertEqual(result.status,200)
        self.assertEqual(result.body,b"<h1>site</h1>")
        self.assertEqual(self.site.read("/","HEAD").body,b"")
        self.assertIn("javascript",dict(self.site.read("/app.js").headers)["content-type"])
    def test_etag_and_if_modified_since(self):
        out=self.site.read("/")
        headers=dict(out.headers)
        self.assertEqual(self.site.read("/",headers=(("if-none-match",headers["etag"]),)).status,304)
        self.assertEqual(self.site.read("/",headers=(("if-modified-since",headers["last-modified"]),)).status,304)
    def test_script_and_hidden_source_not_leaked(self):
        for path in ("/secret.php","/.env","/cgi/hello.cgi","/nonexistent"):
            with self.subTest(path=path):self.assertNotEqual(self.site.read(path).status,200)
    def test_symlink_and_traversal(self):
        os.symlink(self.root/"index.html",self.root/"link.html")
        self.assertNotEqual(self.site.read("/link.html").status,200)
        self.assertNotEqual(self.site.read("/../index.html").status,200)
    def test_size_and_regular_file(self):
        (self.root/"big.bin").write_bytes(b"X"*15)
        self.assertEqual(Site(self.root,max_bytes=10).read("/big.bin").status,413)
    def test_protocol_target_decoding(self):
        self.assertEqual(p.target_decode(b"/index.html?x=1&x=2"),("/index.html","x=1&x=2"))
