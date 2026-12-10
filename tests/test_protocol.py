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


class StrictProtocolTests(unittest.TestCase):
    def setUp(self):
        self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32))
        self.req=p.parse_request(p.Framer().feed(p.request_head("GET","/"))[0],self.profile)

    def test_response_preserves_set_cookie_order(self):
        fields=(("set-cookie","session=z; Path=/"),("set-cookie","session=a; Path=/"))
        raw=p.response_head(self.req,200,b"",fields)
        self.assertEqual(p.parse_response(p.Framer().feed(raw)[0],self.req)[4],fields)

    def test_reject_ambiguous_response_content_length(self):
        for fields in ((("content-length","9"),),(("content-length","01"),)):
            with self.subTest(fields=fields),self.assertRaises(p.ProtocolError):
                p.response_head(self.req,200,b"x",fields)

    def test_bodyless_status_contract(self):
        for status,body,fields in ((204,b"x",()),(204,b"",(("content-length","0"),)),(205,b"x",()),(304,b"x",())):
            with self.subTest(status=status,body=body,fields=fields),self.assertRaises(p.ProtocolError):
                p.response_head(self.req,status,body,fields)
        head_req=p.parse_request(p.Framer().feed(p.request_head("HEAD","/"))[0],self.profile)
        with self.assertRaises(p.ProtocolError):p.response_head(head_req,200,b"x",())
        raw=p.response_head(head_req,200,b"",(("content-length","123"),))
        self.assertEqual(p.parse_response(p.Framer().feed(raw)[0],head_req)[2],0)

    def test_parser_rejects_forged_response_contract(self):
        raw=p.response_head(self.req,200,b"x",(("content-length","1"),))
        malformed=raw[:-1]+b"2"
        with self.assertRaises(p.ProtocolError):p.parse_response(p.Framer().feed(malformed)[0],self.req)
        raw=p.response_head(self.req,400,b"x",())
        malformed=raw[:p.HEADER.size+50]+b"\0"+raw[p.HEADER.size+51:]
        with self.assertRaises(p.ProtocolError):p.parse_response(p.Framer().feed(malformed)[0],self.req)

    def test_identity_content_coding_only(self):
        for fields in ((("content-encoding","gzip"),),(("accept-encoding","br"),)):
            with self.subTest(fields=fields),self.assertRaises(p.ProtocolError):p.fields_encode(fields)

    def test_query_forbidden_escapes_and_path_control_rejected(self):
        for target in (b"/a?x=%00",b"/a?x=%0D",b"/a?x=%0A",b"/a%01",b"//evil/path"):
            with self.subTest(target=target),self.assertRaises(p.ProtocolError):p.target_decode(target)

    def test_options_asterisk_and_original_target(self):
        req=p.parse_request(p.Framer().feed(p.request_head("OPTIONS","*"))[0],self.profile)
        self.assertEqual(req.path,"*")
        req=p.parse_request(p.Framer().feed(p.request_head("GET","/a%20b?q=1&q=2"))[0],self.profile)
        self.assertEqual(req.target,"/a%20b?q=1&q=2")
        with self.assertRaises(p.ProtocolError):p.request_head("GET","*")

    def test_profile_types_fail_as_protocol_errors(self):
        for kwargs in ({"max_active":True},{"max_body":1.5},{"deadline_ms":float("nan")},{"scope_id":"x"*32}):
            params=dict(authority="example.ql:443",service="example/site/v1",scope_id=bytes(32))
            params.update(kwargs)
            with self.subTest(kwargs=kwargs),self.assertRaises(p.ProtocolError):p.Profile(**params)

    def test_empty_body_hash_is_checked_at_head(self):
        raw=p.request_head("GET","/")
        head=p.Framer().feed(raw)[0]
        payload=bytearray(head.payload)
        at=16+1+3+2+1+4
        payload[at+17:at+49]=b"x"*32
        with self.assertRaises(p.ProtocolError):p.parse_request(p.Framer().feed(p.frame(p.REQUEST_HEAD,bytes(payload)))[0],self.profile)


class ControlTests(unittest.TestCase):
    def test_received_binds_both_heads(self):
        raw=p.received(3,b"e"*16,b"q"*32,b"r"*32)
        control=p.parse_control(p.Framer().feed(raw)[0])
        self.assertEqual((control.stream,control.exchange_id,control.head_hash,control.response_hash),(3,b"e"*16,b"q"*32,b"r"*32))
        self.assertEqual(raw[12:],b"\0"*7+b"\3"+b"e"*16+b"q"*32+b"r"*32)

    def test_control_reference_and_codes_are_strict(self):
        examples=[p.ready(3,b"e"*16,0,b"h"*32),p.error(3,b"e"*16,0,b"h"*32,9,0),p.cancel(3,b"e"*16,b"h"*32,4),p.cancel_result(3,b"e"*16,b"h"*32,0),p.drain(3,0)]
        for raw in examples:
            msg=p.Framer().feed(raw)[0]
            self.assertEqual(p.parse_control(msg).stream,3)
            for payload in (msg.payload[:-1],msg.payload+b"x",b"\0"*8+msg.payload[8:]):
                # DRAIN can use cutoff zero; other controls require odd request IDs.
                if msg.kind==p.DRAIN and payload==b"\0"*8+msg.payload[8:]:continue
                with self.subTest(kind=msg.kind),self.assertRaises(p.ProtocolError):
                    p.parse_control(p.Frame(msg.kind,payload,p.frame(msg.kind,payload)))
        for raw in (p.frame(p.DRAIN,bytes(8)+b"\0\1"),p.frame(p.CANCEL,b"\0"*7+b"\3"+b"e"*16+b"h"*32+b"\0\1")):
            with self.assertRaises(p.ProtocolError):p.parse_control(p.Framer().feed(raw)[0])
