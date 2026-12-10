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

"""Regression cases for the application state machine and bounded ownership."""
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch
import tracemalloc
import unittest
from qcs import protocol as p
from qcs.server import serve_connection
from qcs.site import Response,response


def event(kind,stream=0,data=b"",delay=0):
    return SimpleNamespace(kind=kind,stream=stream,data=data,delay=delay)


def request_events(stream,raw,body=b"",parts=None,finish=True):
    result=[event("StreamOpened",stream),event("StreamData",stream,raw)]
    chunks=parts if parts is not None else [body[i:i+p.MAX_FRAME] for i in range(0,len(body),p.MAX_FRAME)]
    result.extend(event("StreamData",stream,p.frame(p.DATA,chunk)) for chunk in chunks)
    result.append(event("StreamData",stream,p.end(p.sha(raw),body)))
    if finish:result.append(event("StreamFinished",stream))
    return result


class ScriptedConnection:
    """Transport boundary double; real QLH1 parsers process all queued bytes."""
    def __init__(self,profile,events=(),flush_ticks=0):
        self.events=deque([event("StreamOpened",1),event("StreamData",1,p.hello(profile))]+list(events))
        self.clock=10.0
        self.closed=False
        self.closing=False
        self.flush_ticks=flush_ticks
        self.controls=[]
        self.responses={}
        self.reset=[]
        self.finished=[]
        self.on_finish=None
        self.send_receipts=False
    @property
    def pending(self):return self.flush_ticks>0
    def write_stream(self,stream,data):
        for msg in p.Framer().feed(data):
            if stream==1:
                self.controls.append(msg)
            elif msg.kind==p.RESPONSE_HEAD:
                self.responses[stream]=msg
                length=int.from_bytes(msg.payload[52:60],"big")
                if length:self.events.append(event("StreamData",1,p.ready(stream,msg.payload[:16],1,p.sha(msg.raw))))
    def finish_stream(self,stream):
        self.finished.append(stream)
        if self.send_receipts and stream in self.responses:
            msg=self.responses[stream]
            self.events.append(event("StreamData",1,p.received(stream,msg.payload[:16],msg.payload[16:48],p.sha(msg.raw))))
        if self.on_finish:self.on_finish(stream)
    def reset_stream(self,stream,code=0):self.reset.append(stream)
    def close(self,code=0):
        self.closing=True
        self.closed=self.flush_ticks==0
    def poll(self,deadline):
        self.clock+=0.01
        if self.closing:
            self.clock+=0.1
            self.flush_ticks=max(0,self.flush_ticks-1)
            self.closed=self.flush_ticks==0
            return None
        if self.events:
            result=self.events.popleft()
            self.clock+=result.delay
            return result
        return None


class CountingHandler:
    def __init__(self,output=None):self.calls=[];self.output=output
    def dispatch(self,req,body):
        self.calls.append((req.method,body))
        return self.output or response(200,b"ok")


class StateMachineTests(unittest.TestCase):
    def setUp(self):self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32))
    def run_server(self,conn,handler,**kwargs):
        with patch("qcs.server.time.monotonic",side_effect=lambda:conn.clock):
            return serve_connection(conn,self.profile,handler,idle_seconds=10,**kwargs)

    def test_noncanonical_body_segmentation_never_dispatches(self):
        raw=p.request_head("POST","/",b"abc")
        conn=ScriptedConnection(self.profile,request_events(3,raw,b"abc",[b"a",b"bc"]))
        handler=CountingHandler()
        with self.assertRaises(p.ProtocolError):self.run_server(conn,handler,max_requests=1)
        self.assertEqual(handler.calls,[])

    def test_deadline_is_absolute_before_dispatch(self):
        raw=p.request_head("POST","/",b"abc",deadline_ms=100)
        events=request_events(3,raw,b"abc")
        events[-1].delay=1
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.run_server(conn,handler,max_requests=1)
        self.assertEqual(handler.calls,[])
        errors=[p.parse_control(msg) for msg in conn.controls if msg.kind==p.ERROR]
        self.assertEqual([(msg.code,msg.disposition) for msg in errors],[(3,0)])

    def test_active_limit_rejects_second_body_without_dispatch(self):
        self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32),max_active=1)
        first=p.request_head("GET","/")
        second=p.request_head("GET","/")
        events=request_events(3,first,finish=False)+request_events(5,second)+[event("StreamReset",3)]
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.run_server(conn,handler,max_requests=2)
        self.assertEqual(handler.calls,[])
        self.assertIn((5,9,0),[(c.stream,c.code,c.disposition) for c in map(p.parse_control,[m for m in conn.controls if m.kind==p.ERROR])])

    def test_cancel_before_open_prevents_late_dispatch(self):
        raw=p.request_head("POST","/",b"abc")
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        events=[event("StreamData",1,p.cancel(3,req.exchange_id,req.head_hash))]+request_events(3,raw,b"abc")
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.run_server(conn,handler,max_requests=1)
        self.assertEqual(handler.calls,[])
        results=[p.parse_control(m) for m in conn.controls if m.kind==p.CANCEL_RESULT]
        self.assertEqual([c.disposition for c in results],[0])

    def test_invalid_handler_headers_become_bounded_500(self):
        raw=p.request_head("GET","/")
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        conn=ScriptedConnection(self.profile,request_events(3,raw))
        self.run_server(conn,CountingHandler(Response(200,(("x-bad","bad\nvalue"),),b"leak")),max_requests=1)
        self.assertEqual(p.parse_response(conn.responses[3],req)[0],500)

    def test_final_response_flush_uses_session_deadline(self):
        raw=p.request_head("GET","/")
        conn=ScriptedConnection(self.profile,request_events(3,raw),flush_ticks=30)
        self.run_server(conn,CountingHandler(),max_requests=1)
        self.assertFalse(conn.pending,"final response was abandoned after one second")

    def test_completed_body_memory_is_released_between_requests(self):
        self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32),max_body=1024*1024,max_active=1)
        first=p.request_head("GET","/")
        conn=ScriptedConnection(self.profile,request_events(3,first))
        class BodyHandler:
            def dispatch(self,req,body):return response(200,b"x"*(1024*1024))
        def next_request(stream):
            if stream<41:conn.events.extend(request_events(stream+2,p.request_head("GET","/")))
        conn.on_finish=next_request
        tracemalloc.start()
        try:
            self.assertEqual(self.run_server(conn,BodyHandler(),max_requests=20),20)
            peak=tracemalloc.get_traced_memory()[1]
        finally:tracemalloc.stop()
        self.assertLess(peak,8*1024*1024,"completed response bodies accumulated for session lifetime")


    def test_cancel_during_partial_head_preserves_other_exchange(self):
        raw=p.request_head("POST","/",b"abc")
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        other=p.request_head("GET","/")
        events=[event("StreamOpened",3),event("StreamData",3,raw[:40]),event("StreamData",1,p.cancel(3,req.exchange_id,req.head_hash)),event("StreamOpened",5),event("StreamData",3,raw[40:]),event("StreamData",3,p.frame(p.DATA,b"abc")),event("StreamData",3,p.end(req.head_hash,b"abc")),event("StreamFinished",3),event("StreamData",5,other+p.end(p.sha(other),b"")),event("StreamFinished",5)]
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.assertEqual(self.run_server(conn,handler,max_requests=2),1)
        self.assertEqual(handler.calls,[("GET",b"")])

    def test_pending_head_occupies_active_slot(self):
        self.profile=p.Profile("example.ql:443","example/site/v1",bytes(32),max_active=1)
        raw=p.request_head("GET","/")
        events=[event("StreamOpened",3)]+request_events(5,raw)+[event("StreamReset",3)]
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.run_server(conn,handler,max_requests=2)
        self.assertEqual(handler.calls,[])

    def test_received_does_not_block_next_exchange(self):
        first=p.request_head("GET","/")
        conn=ScriptedConnection(self.profile,request_events(3,first))
        conn.send_receipts=True
        def next_request(stream):
            if stream==3:conn.events.extend(request_events(5,p.request_head("GET","/")))
        conn.on_finish=next_request
        handler=CountingHandler()
        self.assertEqual(self.run_server(conn,handler,max_requests=2),2)
        self.assertEqual(len(handler.calls),2)


    def test_reordered_lower_stream_does_not_bypass_admission_cap(self):
        higher=p.request_head("GET","/")
        lower=p.request_head("GET","/")
        events=request_events(5,higher,finish=False)+request_events(3,lower)+[event("StreamReset",5)]
        conn=ScriptedConnection(self.profile,events)
        handler=CountingHandler()
        self.run_server(conn,handler,max_requests=1)
        self.assertEqual(handler.calls,[])
        errors=[p.parse_control(msg) for msg in conn.controls if msg.kind==p.ERROR]
        self.assertEqual([(msg.stream,msg.code) for msg in errors],[(3,9)])
