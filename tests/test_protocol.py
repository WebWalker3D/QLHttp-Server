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

import dataclasses
import struct
import unittest
from qcs import protocol as p

class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.scope=b"\0"*32
        self.profile=p.Profile("example.ql:443","example/site/v1",self.scope)
    def test_context_is_scoped_and_hello_round_trip(self):
        raw=p.hello(self.profile,bytes(range(16)))
        digest=p.parse_hello(raw,self.profile)
        w=p.welcome(self.profile,digest,bytes(range(16)))
        p.parse_welcome(w,self.profile,digest)
        wrong=p.Profile("other.ql:443","example/site/v1",self.scope)
        with self.assertRaises(p.ProtocolError):p.parse_hello(raw,wrong)
        with self.assertRaises(p.ProtocolError):p.parse_welcome(w,wrong,digest)
    def test_corrupted_hello_and_noncanonical_frame(self):
        raw=p.hello(self.profile)
        with self.assertRaises(p.ProtocolError):p.parse_hello(raw[:-1],self.profile)
        with self.assertRaises(p.ProtocolError):p.Framer().feed(raw[:5]+b"\1"+raw[6:])
        with self.assertRaises(p.ProtocolError):p.Framer().feed(p.HEADER.pack(b"QLH1",p.DATA,0,0,65537))
    def test_partial_framing_and_tail(self):
        a=p.Framer();raw=p.frame(p.END,b"x"*72)
        self.assertEqual(a.feed(raw[:8]),[])
        self.assertEqual(a.feed(raw[8:]),[p.Frame(p.END,b"x"*72,raw)])
        a.finish()
        a.feed(raw[:10])
        with self.assertRaises(p.ProtocolError):a.finish()
    def test_maximum_valid_data_frame_reassembles_from_short_records(self):
        payload=b"x"*65536
        raw=p.frame(p.DATA,payload)
        framer=p.Framer()
        accepted=[]
        for offset in range(0,len(raw),997):
            accepted.extend(framer.feed(raw[offset:offset+997]))
        self.assertEqual(len(accepted),1)
        self.assertEqual(accepted[0].payload,payload)
        framer.finish()

    def test_bounded_authority(self):
        for authority in ("http://example:443","x:0","example:00080","Example:443","x.ql","x..ql:443","x-.ql:443","[::1]:443"):
            with self.subTest(authority=authority):
                with self.assertRaises(p.ProtocolError):p.Profile(authority,"example/site/v1",self.scope)
    def test_request_response_body_and_hash(self):
        raw=p.request_head("GET","/assets/a.js",fields=(("accept","*/*"),),exchange_id=b"a"*16)
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        self.assertEqual((req.method,req.path,req.length),("GET","/assets/a.js",0))
        body=b"hello"
        rsp=p.response_head(req,200,body,(("content-type","text/plain"),("etag",'"abc"')))
        status,disp,length,digest,headers=p.parse_response(p.Framer().feed(rsp)[0],req)
        self.assertEqual((status,disp,length,digest),(200,1,5,p.sha(body)))
        p.verify_end(p.Framer().feed(p.end(p.sha(rsp),body))[0].payload,p.sha(rsp),body)
        with self.assertRaises(p.ProtocolError):p.verify_end(p.Framer().feed(p.end(p.sha(rsp),body))[0].payload,p.sha(rsp),b"BAD")
    def test_fields_order_duplicates_and_prohibited(self):
        for fields in [(("z","a"),("a","b")),(("cookie","a"),("cookie","b")),(("connection","keep-alive"),),(("x","hello\nworld"),)]:
            with self.subTest(fields=fields):
                with self.assertRaises(p.ProtocolError):p.fields_encode(fields)
        good=p.fields_encode((("content-type","text/plain"),("set-cookie","a=1"),("set-cookie","b=2")),response=True)
        self.assertEqual(p.fields_decode(good,0,response=True)[0][-1],("set-cookie","b=2"))
    def test_paths_reject_traversal_and_bad_escape(self):
        invalid=[b"/a/../b",b"/./b",b"/a/%2F/b",b"/a/%2E%2E/b",b"/a\\b",b"/x#f",b"/foo%00",b"/bad%zz",b"http://x/a",b"/a%62"]
        for target in invalid:
            with self.subTest(target=target):
                with self.assertRaises(p.ProtocolError):p.target_decode(target)
    def test_method_body_policy(self):
        with self.assertRaises(p.ProtocolError):p.request_head("GET","/",b"x")
        raw=p.request_head("POST","/api/submit",body=b"abc")
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        self.assertEqual((req.method,req.length,req.digest),("POST",3,p.sha(b"abc")))
        with self.assertRaises(p.ProtocolError):p.response_head(req,200,b"x",(),disposition=0)
    def test_bad_limits_and_shard_not_implicitly_enabled(self):
        with self.assertRaises(p.ProtocolError):p.Profile("site.ql:443","service",self.scope,max_body=2**26)
        raw=bytearray(p.request_head("GET","/"))
        # Response-feature bitmap resides 41 bytes before field count.
        raw[-43]=1
        with self.assertRaises(p.ProtocolError):p.parse_request(p.Framer().feed(bytes(raw))[0],self.profile)
