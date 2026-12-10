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
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from qcs.site import Response, Site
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

    def test_directory_index_cannot_disclose_dynamic_source(self):
        site=Site(self.root,index=("secret.php",))
        result=site.read("/")
        self.assertEqual(result.status,404)
        self.assertNotIn(b"SECRET",result.body)

    def test_source_backups_and_database_sidecars_are_private(self):
        for name in ("secret.php.bak", "secret.php~", "secret.php.old", "secret.php.txt", "secret.php.disabled", "secret.php.gz", "settings.ini.save", "data.sqlite-wal", "data.sqlite-shm", "app.cjs", "addon.node", "app.pyc", "config.yaml", "package.json", "composer.lock"):
            with self.subTest(name=name):
                (self.root/name).write_bytes(b"PRIVATE")
                result=self.site.read("/"+name)
                self.assertEqual(result.status,404)
                self.assertNotIn(b"PRIVATE",result.body)

    def test_fifo_does_not_block_the_listener(self):
        os.mkfifo(self.root/"pipe.txt")
        code="from qcs.site import Site; import sys; print(Site(sys.argv[1]).read('/pipe.txt').status)"
        try:
            run=subprocess.run([sys.executable,"-c",code,str(self.root)],capture_output=True,text=True,timeout=1)
        except subprocess.TimeoutExpired:
            self.fail("static request blocked opening a FIFO")
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(run.stdout.strip(),"403")

    def test_directory_redirect_preserves_query_and_encodes_path(self):
        directory=self.root/"some space"
        directory.mkdir()
        (directory/"index.html").write_bytes(b"nested")
        result=self.site.read("/some space",query="x=1&x=2")
        self.assertEqual(result.status,308)
        self.assertEqual(dict(result.headers)["location"],"/some%20space/?x=1&x=2")
        self.assertEqual(self.site.read("/some space/").body,b"nested")

    def test_regular_file_trailing_slash_is_not_a_file(self):
        self.assertEqual(self.site.read("/index.html/").status,404)

    def test_head_errors_have_no_body_and_retain_representation_length(self):
        for path in ("/absent", "/secret.php", "/.env"):
            with self.subTest(path=path):
                get=self.site.read(path)
                head=self.site.read(path,"HEAD")
                self.assertEqual(head.status,get.status)
                self.assertEqual(head.body,b"")
                self.assertEqual(dict(head.headers)["content-length"],str(len(get.body)))

    def test_with_head_preserves_each_cookie_and_existing_length(self):
        output=Response(200,(("content-length","3"),("set-cookie","a=1"),("set-cookie","b=2")),b"abc").with_head()
        self.assertEqual(output.body,b"")
        self.assertEqual([value for name,value in output.headers if name=="set-cookie"],["a=1","b=2"])
        self.assertEqual(dict(output.with_head().headers)["content-length"],"3")

    def test_if_none_match_supports_weak_tags_lists_and_star(self):
        tag=dict(self.site.read("/").headers)["etag"]
        for value in ("*", "W/"+tag, '"unrelated", W/'+tag):
            with self.subTest(value=value):
                result=self.site.read("/",headers=(("if-none-match",value),))
                self.assertEqual(result.status,304)
                self.assertEqual(result.body,b"")

    def test_if_modified_since_does_not_hide_next_second_update(self):
        os.utime(self.root/"index.html",(1_700_000_000,1_700_000_000))
        date=dict(self.site.read("/").headers)["last-modified"]
        os.utime(self.root/"index.html",(1_700_000_001,1_700_000_001))
        self.assertEqual(self.site.read("/",headers=(("if-modified-since",date),)).status,200)

    def test_preconditions_follow_http_order(self):
        initial=dict(self.site.read("/").headers)
        self.assertEqual(self.site.read("/",headers=(("if-match",'"stale"'),)).status,412)
        self.assertEqual(self.site.read("/",headers=(("if-match","W/"+initial["etag"]),)).status,412)
        fields=(("if-none-match",'"stale"'),("if-modified-since",initial["last-modified"]))
        self.assertEqual(self.site.read("/",headers=fields).status,200)

    def test_single_open_and_suffix_ranges(self):
        (self.root/"range.bin").write_bytes(b"0123456789")
        for value,body,content_range in (("bytes=2-5",b"2345","bytes 2-5/10"),("bytes=7-",b"789","bytes 7-9/10"),("bytes=-3",b"789","bytes 7-9/10"),("bytes=0-99",b"0123456789","bytes 0-9/10")):
            with self.subTest(value=value):
                result=self.site.read("/range.bin",headers=(("range",value),))
                self.assertEqual(result.status,206)
                self.assertEqual(result.body,body)
                self.assertEqual(dict(result.headers)["content-range"],content_range)
                self.assertEqual(dict(result.headers)["content-length"],str(len(body)))
                self.assertEqual(dict(result.headers)["accept-ranges"],"bytes")

    def test_unsatisfiable_range_reports_complete_size(self):
        (self.root/"range.bin").write_bytes(b"0123456789")
        for value in ("bytes=10-", "bytes=-0", "bytes=20-30"):
            with self.subTest(value=value):
                result=self.site.read("/range.bin",headers=(("range",value),))
                self.assertEqual(result.status,416)
                self.assertEqual(dict(result.headers)["content-range"],"bytes */10")

    def test_unsupported_ranges_are_ignored_and_head_is_full_representation(self):
        for value in ("bytes=5-2", "bytes=0-1,3-4", "items=0-1", "bytes=wat"):
            with self.subTest(value=value):
                self.assertEqual(self.site.read("/",headers=(("range",value),)).status,200)
        head=self.site.read("/","HEAD",(("range","bytes=0-1"),))
        self.assertEqual(head.status,200)
        self.assertEqual(dict(head.headers)["content-length"],"13")
        self.assertEqual(head.body,b"")

    def test_if_range_requires_strong_tag_or_exact_date(self):
        base=dict(self.site.read("/").headers)
        for value,expected in ((base["etag"],206),(base["last-modified"],206),("W/"+base["etag"],200),('"stale"',200),("Thu, 01 Jan 2099 00:00:00 GMT",200)):
            with self.subTest(value=value):
                result=self.site.read("/",headers=(("range","bytes=0-1"),("if-range",value)))
                self.assertEqual(result.status,expected)

    def test_open_for_handler_retains_validated_file_descriptor(self):
        fd,info,matched=self.site.open_for_handler("/secret.php")
        try:
            (self.root/"secret.php").unlink()
            (self.root/"secret.php").write_bytes(b"REPLACEMENT")
            self.assertEqual(matched,"/secret.php")
            self.assertEqual(os.read(fd,info.st_size),b"<?php echo 'SECRET'; ?>")
        finally:
            os.close(fd)
