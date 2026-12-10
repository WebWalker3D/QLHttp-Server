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

"""Single-peer QLH1-over-QLS6 server prototype, with bounded exchanges.

The current Quantum Leap session API owns one socket per authenticated peer.
This intentionally does not claim multi-tenant public web hosting or HTTP/3.
"""
from __future__ import annotations
from dataclasses import dataclass,field
import hashlib
import time
from . import protocol as p
from .site import Response,response

@dataclass
class _Exchange:
    framer:p.Framer=field(default_factory=p.Framer)
    req:p.Request|None=None
    req_body:bytearray=field(default_factory=bytearray)
    got_end:bool=False
    finished:bool=False
    response:Response|None=None
    reply_head:bytes=b""
    sending:bool=False
    sent_head:bool=False
    sent_offset:int=0
    sent_end:bool=False
    pending_ready:bool=False

def _queue(connection,stream:int,data:bytes):
    try:
        connection.write_stream(stream,data)
        return True
    except BufferError:
        return False

def serve_connection(connection,profile:p.Profile,handlers,*,idle_seconds=30,max_requests=100):
    """Serve QLH1 messages; a stream's verified request is dispatched at most once."""
    control=p.Framer()
    setup=False
    seen_control=False
    exchanges={}
    used_exchange_ids=set()
    last=time.monotonic()
    completed=0
    while not connection.closed and completed<max_requests and time.monotonic()-last<idle_seconds:
        for stream,x in list(exchanges.items()):
            if x.response is None:
                continue
            if not x.sent_head:
                if not _queue(connection,stream,x.reply_head): continue
                x.sent_head=True
                if not x.response.body: x.sending=True
            if x.sending and not x.sent_end:
                body=x.response.body
                if x.sent_offset<len(body):
                    part=body[x.sent_offset:x.sent_offset+65536]
                    if not _queue(connection,stream,p.frame(p.DATA,part)): continue
                    x.sent_offset+=len(part)
                if x.sent_offset==len(body):
                    if not _queue(connection,stream,p.end(p.sha(x.reply_head),body)):continue
                    connection.finish_stream(stream)
                    x.sent_end=True
                    completed+=1
        event=connection.poll(time.monotonic()+.01)
        if event is None: continue
        last=time.monotonic()
        if event.kind=="Closed":break
        if event.kind=="StreamOpened":
            if not seen_control:
                if event.stream!=1: raise p.ProtocolError("first stream must be control")
                seen_control=True
            elif not setup or event.stream==1 or event.stream%2!=1 or event.stream in exchanges:
                raise p.ProtocolError("invalid exchange stream")
            elif len(exchanges)>=min(127,max_requests):
                raise p.ProtocolError("session exchange capacity exhausted")
            else: exchanges[event.stream]=_Exchange()
        elif event.kind=="StreamData":
            if event.stream==1:
                for msg in control.feed(event.data):
                    if not setup:
                        if msg.kind!=p.HELLO:raise p.ProtocolError("expected HELLO")
                        h=p.parse_hello(msg.raw,profile)
                        if not _queue(connection,1,p.welcome(profile,h)):
                            raise p.ProtocolError("control queue full")
                        setup=True
                    elif msg.kind==p.BODY_READY:
                        if len(msg.payload)!=57:raise p.ProtocolError("invalid BODY_READY")
                        stream=int.from_bytes(msg.payload[:8],"big")
                        x=exchanges.get(stream)
                        if (x is None or x.response is None or x.sending or
                            msg.payload[8:24]!=x.req.exchange_id or msg.payload[24]!=1 or
                            msg.payload[25:]!=p.sha(x.reply_head)):
                            raise p.ProtocolError("unexpected BODY_READY")
                        x.sending=True
                    else: raise p.ProtocolError("unsupported QLH1 control")
            else:
                x=exchanges.get(event.stream)
                if x is None:raise p.ProtocolError("unknown exchange stream")
                for msg in x.framer.feed(event.data):
                    if x.req is None:
                        x.req=p.parse_request(msg,profile)
                        if x.req.exchange_id in used_exchange_ids:
                            raise p.ProtocolError("reused QLH1 exchange identifier")
                        used_exchange_ids.add(x.req.exchange_id)
                        if x.req.length:
                            if not _queue(connection,1,p.ready(event.stream,x.req.exchange_id,0,x.req.head_hash)):
                                raise p.ProtocolError("control queue full")
                    elif msg.kind==p.DATA and not x.got_end:
                        if len(x.req_body)+len(msg.payload)>x.req.length:raise p.ProtocolError("oversized body")
                        x.req_body.extend(msg.payload)
                    elif msg.kind==p.END and not x.got_end:
                        if len(x.req_body)!=x.req.length or p.sha(x.req_body)!=x.req.digest:
                            raise p.ProtocolError("invalid request body hash")
                        p.verify_end(msg.payload,x.req.head_hash,bytes(x.req_body))
                        x.got_end=True
                    else:raise p.ProtocolError("unexpected request frame")
        elif event.kind=="StreamFinished":
            if event.stream==1:raise p.ProtocolError("QLH1 control ended before connection")
            x=exchanges.get(event.stream)
            if x is None or x.finished or not x.got_end:
                raise p.ProtocolError("exchange ended early")
            x.framer.finish()
            x.finished=True
            try:
                output=handlers.dispatch(x.req,bytes(x.req_body))
            except Exception:
                output=response(500,b"Internal Server Error")
            if len(output.body)>profile.max_body:
                output=response(500,b"Handler exceeded QLH1 body limit")
            x.response=output
            x.reply_head=p.response_head(x.req,output.status,output.body,output.headers)
        elif event.kind=="StreamReset":
            if event.stream==1:raise p.ProtocolError("control stream reset")
            # Dropped exchanges are not replayed; the client must open a new attempt.
            exchanges.pop(event.stream,None)
        elif event.kind=="Direct":
            raise p.ProtocolError("QLH1 forbids Direct messages")
    try:connection.close()
    except RuntimeError:pass
    until=time.monotonic()+1
    while connection.pending and time.monotonic()<until:
        connection.poll(min(until,time.monotonic()+.01))
    return completed
