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

"""Client checks at the QLS6 stream boundary; real sessions are tested separately."""
from collections import deque
from types import SimpleNamespace
import unittest
import time
from qcs import protocol as p
from qcs.client import Client


def ev(kind,stream,data=b""):
    return SimpleNamespace(kind=kind,stream=stream,data=data)


class PeerConnection:
    def __init__(self,profile,*,corrupt=None,receipt_loss=False,backpressure=False):
        self.profile=profile
        self.events=deque()
        self.next_stream=1
        self.closed=False
        self.pending=False
        self.corrupt=corrupt
        self.receipt_loss=receipt_loss
        self.backpressure=backpressure
        self.blocked=set()
        self.req=None
        self.upload=bytearray()
        self.requests=[]
        self.reply_body=b"verified body"
        self.resets=[]
        self.raw=None
        self.strict_deadlines=False
        self.cancel_queued=False
        self.cancel_delivered=False
    def open_stream(self,priority=1):
        value=self.next_stream;self.next_stream+=2;return value
    def write_stream(self,stream,data):
        if self.backpressure and stream!=1 and data not in self.blocked:
            self.blocked.add(data)
            raise BufferError("bounded transport queue full")
        for msg in p.Framer().feed(data):
            if stream==1 and msg.kind==p.HELLO:
                raw=p.welcome(self.profile,p.sha(msg.raw))
                if self.corrupt=="setup_tail":raw+=b"Q"
                self.events.append(ev("StreamData",1,raw))
            elif stream==1 and msg.kind==p.BODY_READY:
                chunks=[self.reply_body]
                if self.corrupt=="segmentation":chunks=[self.reply_body[:1],self.reply_body[1:]]
                self.events.extend(ev("StreamData",3,p.frame(p.DATA,c)) for c in chunks)
                if self.corrupt!="missing_end":self.events.append(ev("StreamData",3,p.end(p.sha(self.raw),self.reply_body)))
                self.events.append(ev("StreamFinished",3))
            elif stream==1 and msg.kind==p.CANCEL:
                self.cancel_queued=True
                self.pending=True
            elif stream==1 and msg.kind==p.RECEIVED:
                if self.receipt_loss:raise OSError("receipt carrier lost after verified response")
            elif stream!=1 and msg.kind==p.REQUEST_HEAD:
                self.req=p.parse_request(msg,self.profile)
                if self.corrupt=="busy":self.events.append(ev("StreamData",1,p.error(stream,self.req.exchange_id,0,self.req.head_hash,9,0)))
                elif self.req.length:self.events.append(ev("StreamData",1,p.ready(stream,self.req.exchange_id,0,self.req.head_hash)))
            elif stream!=1 and msg.kind==p.DATA:self.upload.extend(msg.payload)
            elif stream!=1 and msg.kind==p.END:p.verify_end(msg.payload,self.req.head_hash,bytes(self.upload))
            else:raise AssertionError("unexpected client message")
    def finish_stream(self,stream):
        self.requests.append((self.req,bytes(self.upload)))
        if self.corrupt=="stall":return
        self.raw=p.response_head(self.req,200,self.reply_body,())
        if self.corrupt=="digest":
            bad=bytearray(self.raw);bad[12+51+17]^=1;self.raw=bytes(bad)
        self.events.append(ev("StreamData",stream,self.raw))
    def reset_stream(self,stream,code=0):self.resets.append(stream)
    def poll(self,deadline):
        if self.strict_deadlines and deadline<=time.monotonic():return None
        if self.cancel_queued:
            self.cancel_delivered=True
            self.pending=False
        return self.events.popleft() if self.events else None


class ClientBoundaryTests(unittest.TestCase):
    def setUp(self):self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32))
    def test_upload_retries_backpressure_without_repeating_request(self):
        conn=PeerConnection(self.profile,backpressure=True)
        data=b"verified upload"*7000
        status,fields,body=Client(conn,self.profile).request("/upload",method="POST",body=data,timeout=2)
        self.assertEqual((status,body),(200,b"verified body"))
        self.assertEqual(len(conn.requests),1)
        self.assertEqual(conn.requests[0][1],data)
        self.assertEqual(conn.requests[0][0].digest,p.sha(data))
    def test_receipt_loss_does_not_revoke_verified_response(self):
        conn=PeerConnection(self.profile,receipt_loss=True)
        self.assertEqual(Client(conn,self.profile).request("/",timeout=2)[2],b"verified body")
    def test_response_bytes_are_never_exposed_before_verification(self):
        for corrupt in ("digest","segmentation","missing_end"):
            with self.subTest(corrupt=corrupt):
                conn=PeerConnection(self.profile,corrupt=corrupt)
                client=Client(conn,self.profile)
                with self.assertRaises(p.ProtocolError):client.request("/",timeout=2)
                with self.assertRaises(p.ProtocolError):client.request("/",timeout=2)
                self.assertEqual(len(conn.requests),1)
    def test_bad_setup_poisoned_connection_cannot_be_reused(self):
        conn=PeerConnection(self.profile,corrupt="setup_tail")
        client=Client(conn,self.profile)
        with self.assertRaises(p.ProtocolError):client.request("/",timeout=2)
        self.assertTrue(client.failed)
        self.assertEqual(conn.requests,[])

    def test_rejected_upload_is_reset_without_resubmission(self):
        from qcs.client import RemoteError
        conn=PeerConnection(self.profile,corrupt="busy")
        client=Client(conn,self.profile)
        with self.assertRaises(RemoteError) as error:client.request("/",method="POST",body=b"payload",timeout=2)
        self.assertEqual((error.exception.code,error.exception.disposition),(9,0))
        self.assertEqual(conn.requests,[])
        self.assertEqual(conn.resets,[3])

    def test_receipt_failure_requires_reconnect_for_next_request(self):
        conn=PeerConnection(self.profile,receipt_loss=True)
        client=Client(conn,self.profile)
        self.assertEqual(client.request("/",timeout=2)[2],b"verified body")
        self.assertTrue(client.failed)
        with self.assertRaises(p.ProtocolError):client.request("/",timeout=2)

    def test_pending_drain_is_read_before_next_request_is_opened(self):
        conn=PeerConnection(self.profile)
        conn.strict_deadlines=True
        client=Client(conn,self.profile)
        self.assertEqual(client.request("/",timeout=2)[0],200)
        conn.events.append(ev("StreamData",1,p.drain(3)))
        with self.assertRaises(p.ProtocolError):client.request("/",timeout=2)
        self.assertEqual(len(conn.requests),1)
        self.assertEqual(conn.next_stream,5)

    def test_timeout_cancel_gets_a_real_transport_poll_budget(self):
        conn=PeerConnection(self.profile,corrupt="stall")
        conn.strict_deadlines=True
        client=Client(conn,self.profile)
        with self.assertRaises(TimeoutError):client.request("/",timeout=.02)
        self.assertTrue(conn.cancel_delivered)
