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
from types import SimpleNamespace
import tempfile
import unittest
from qcs.site import Site
from qcs.handlers import Handlers

class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/"cgi-bin").mkdir()
        self.site=Site(self.root)
    def req(self,path="/cgi-bin/test.cgi",method="GET",query="",fields=()):
        return SimpleNamespace(path=path,method=method,query=query,fields=fields)
    def executable(self,path,text):
        p=self.root/path
        p.write_text(text)
        p.chmod(0o700)
        return p
    def test_cgi_off_by_default(self):
        self.executable("cgi-bin/test.cgi","#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\nRUN'\n")
        self.assertEqual(Handlers(self.site).dispatch(self.req(),b"").status,404)
    def test_explicit_cgi_and_no_shell_interpolation(self):
        self.executable("cgi-bin/test.cgi","#!/bin/sh\nprintf 'Status: 201 Created\\nContent-Type: text/plain\\n\\n'\ncat\n")
        r=Handlers(self.site,cgi_dir="/cgi-bin").dispatch(self.req(method="POST",query="foo=1"),b"payload")
        self.assertEqual(r.status,201)
        self.assertEqual(r.body,b"payload")
        self.assertEqual(dict(r.headers)["content-type"],"text/plain")
    def test_php_bridge_without_php_fpm(self):
        binary=self.executable("fake-php-cgi","#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\nPHP-CGI invoked'\n")
        (self.root/"home.php").write_text("<?php")
        r=Handlers(self.site,php_cgi=binary).dispatch(self.req("/home.php"),b"")
        self.assertEqual(r.status,200)
        self.assertEqual(r.body,b"PHP-CGI invoked")
    def test_unconfigured_php_does_not_expose_source(self):
        (self.root/"home.php").write_text("<?php SECRET")
        r=Handlers(self.site).dispatch(self.req("/home.php"),b"")
        self.assertEqual(r.status,404)
    def test_non_executable_cgi_is_rejected(self):
        (self.root/"cgi-bin"/"test.cgi").write_text("test")
        r=Handlers(self.site,cgi_dir="/cgi-bin").dispatch(self.req(),b"")
        self.assertEqual(r.status,403)
