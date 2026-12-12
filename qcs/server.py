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

"""Bounded QLH1 RAW exchanges over a single owned authenticated QLS6 session.

Only this event pump touches the transport. Handler calls are synchronous and
must enforce their own execution timeout; cancellation cannot roll back effects.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass,field
import time
from . import protocol as p
from .site import Response,response

BODY_BUDGET=80*1024*1024
MAX_CONTROLS=1024


@dataclass
class _Exchange:
    opened:float
    deadline:float
    framer:p.Framer=field(default_factory=p.Framer)
    req:p.Request|None=None
    req_body:bytearray=field(default_factory=bytearray)
    got_end:bool=False
    finished:bool=False
    dispatched:bool=False
    terminal:bool=False
    reservation:int=0
    reject_code:int=0
    request_ready:bool=False
    response:Response|None=None
    reply_head:bytes=b""
    reply_end:bytes=b""
    sending:bool=False
    sent_head:bool=False
    sent_offset:int=0
    sent_end:bool=False
    ready_seen:bool=False
    receipt_seen:bool=False
    error_seen:bool=False
    cancellation:p.Control|None=None
    discarded:int=0


def _queue(connection,stream:int,data:bytes)->bool:
    try:
        connection.write_stream(stream,data)
        return True
    except BufferError:
        return False


def _fallback(req,limit):
    body=b"Internal Server Error"
    if len(body)>limit or req.method=="HEAD":body=b""
    return response(500,body)


def _handler_response(handlers,req,body,limit):
    """Keep invalid application output out of the transport state machine."""
    try:
        if req.method in ("TRACE","CONNECT"):
            output=response(405,b"Method Not Allowed",extra={"allow":"GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS"})
        elif req.method not in ("GET","HEAD","POST","PUT","PATCH","DELETE","OPTIONS"):
            output=response(501,b"Not Implemented")
        elif req.method=="OPTIONS" and req.path=="*":
            output=Response(204,(("allow","GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS"),),b"")
        else:
            output=handlers.dispatch(req,body)
        if not isinstance(output,Response) or type(output.body) is not bytes or len(output.body)>limit:
            raise ValueError("handler response exceeds the configured contract")
        if req.method=="HEAD" and output.body:output=output.with_head()
        head=p.response_head(req,output.status,output.body,output.headers)
    except Exception:
        output=_fallback(req,limit)
        head=p.response_head(req,output.status,output.body,output.headers)
    return output,head,p.end(p.sha(head),output.body)


def serve_connection(connection,profile:p.Profile,handlers,*,idle_seconds=30,max_requests=100,max_buffer_bytes=BODY_BUDGET,virtual_hosts=None):
    """Serve verified requests at most once, with bounded active and lifetime state.

    A successful response count records queued complete replies, not application
    durability. RECEIVED additionally confirms peer verification. No retry occurs.
    """
    if type(max_requests) is not int or not 1<=max_requests<=127:
        raise ValueError("max_requests must be 1..127")
    if type(max_buffer_bytes) is not int or not 1<=max_buffer_bytes<=BODY_BUDGET:
        raise ValueError("invalid QLH1 application buffer budget")
    if not isinstance(idle_seconds,(int,float)) or not 0<idle_seconds<=300:
        raise ValueError("invalid session idle deadline")
    control=p.Framer()
    controls=deque()
    setup=False
    seen_control=False
    received_controls=sent_controls=0
    exchanges={}
    tombstones={}
    used_exchange_ids={}
    start=last=time.monotonic()
    completed=admitted=reserved=0
    cutoff=None

    def emit(raw,callback=None):
        nonlocal sent_controls
        sent_controls+=1
        if sent_controls>MAX_CONTROLS:raise p.ProtocolError("control frame budget exhausted")
        controls.append((raw,callback))

    def release(x):
        nonlocal reserved
        reserved-=x.reservation
        x.reservation=0
        x.req_body.clear()
        x.response=None
        x.reply_end=b""
        # A cancellation can overtake a partially delivered HEAD. Preserve its
        # bounded prefix so later bytes can still be matched to the tombstone.
        if x.req is not None or x.cancellation is None:
            x.framer.buffer.clear()

    def terminate(stream,x,code=None):
        if x.terminal:return
        if code is not None and x.req is not None:
            emit(p.error(stream,x.req.exchange_id,0,x.req.head_hash,code,1 if x.dispatched else 0))
        try:connection.reset_stream(stream,code or 4)
        except ValueError:pass
        x.terminal=True
        release(x)

    def correlate(c,x,*,response_hash=False):
        expected=p.sha(x.reply_head) if response_hash else x.req.head_hash
        if c.exchange_id!=x.req.exchange_id or c.head_hash!=expected:
            raise p.ProtocolError("control does not match exchange")

    def claim_id(exchange,stream):
        previous=used_exchange_ids.get(exchange)
        if previous is not None and previous!=stream:
            raise p.ProtocolError("reused exchange identifier")
        used_exchange_ids[exchange]=stream

    try:
        while not connection.closed:
            now=time.monotonic()
            if now-last>=idle_seconds:break
            if not setup and now-start>=5:raise p.ProtocolError("QLH1 setup deadline")
            for stream,x in exchanges.items():
                if not x.terminal and now>=x.deadline:
                    if x.req is None:raise p.ProtocolError("request HEAD deadline")
                    terminate(stream,x,3)
            while controls:
                raw,callback=controls[0]
                if not _queue(connection,1,raw):break
                controls.popleft()
                if callback:callback()
            for stream,x in exchanges.items():
                if x.response is None or x.terminal:continue
                if not x.sent_head:
                    if not _queue(connection,stream,x.reply_head):continue
                    x.sent_head=True
                    if not x.response.body:x.sending=True
                if x.sending:
                    body=x.response.body
                    if x.sent_offset<len(body):
                        # Bound work per exchange before returning to the event
                        # pump. The transport still applies its queue limits.
                        for _ in range(8):
                            if x.sent_offset == len(body):
                                break
                            part=body[x.sent_offset:x.sent_offset+p.MAX_FRAME]
                            if not _queue(connection,stream,p.frame(p.DATA,part)):
                                break
                            x.sent_offset+=len(part)
                    if x.sent_offset==len(body):
                        if not _queue(connection,stream,x.reply_end):continue
                        connection.finish_stream(stream)
                        x.sent_end=x.terminal=True
                        completed+=1
                        release(x)
            if cutoff is not None and not controls and exchanges and all(x.terminal for x in exchanges.values()):
                break
            event=connection.poll(time.monotonic()+.01)
            if event is None:continue
            last=time.monotonic()
            if event.kind=="Closed":break
            if event.kind=="StreamOpened":
                if not seen_control:
                    if event.stream!=1:raise p.ProtocolError("first stream must be control")
                    seen_control=True
                    continue
                if not setup or not 3<=event.stream<=255 or event.stream%2!=1 or event.stream in exchanges:
                    raise p.ProtocolError("invalid request stream")
                now=time.monotonic()
                x=_Exchange(now,now+5)
                if sum(not y.terminal and not y.reject_code for y in exchanges.values())>=profile.max_active:
                    x.reject_code=9
                exchanges[event.stream]=x
                # DRAIN does not promise admission for lower IDs that arrive
                # later. Count actual admissions even when OPENs are reordered.
                if cutoff is not None:x.reject_code=9
                else:
                    admitted+=1
                    if admitted==max_requests:
                        cutoff=max(exchanges)
                        emit(p.drain(cutoff))
                if event.stream in tombstones:
                    x.cancellation=tombstones[event.stream]
                    x.terminal=True
                    try:connection.reset_stream(event.stream,4)
                    except ValueError:pass
                continue
            if event.kind=="StreamData" and event.stream==1:
                if not seen_control:raise p.ProtocolError("control data before OPEN")
                for message in control.feed(event.data):
                    received_controls+=1
                    if received_controls>MAX_CONTROLS:raise p.ProtocolError("control frame budget exhausted")
                    if not setup:
                        if message.kind!=p.HELLO:raise p.ProtocolError("expected HELLO")
                        if virtual_hosts:
                            authority=p.hello_authority(message.raw)
                            if authority!=profile.authority.encode("ascii"):
                                host=virtual_hosts.get(authority)
                                if host is None:raise p.ProtocolError("unknown virtual host authority")
                                profile,handlers=host
                        digest=p.parse_hello(message.raw,profile)
                        emit(p.welcome(profile,digest))
                        setup=True
                        continue
                    c=p.parse_control(message)
                    x=exchanges.get(c.stream)
                    if c.kind==p.CANCEL:
                        if c.stream in tombstones or x is not None and x.cancellation is not None:
                            raise p.ProtocolError("duplicate cancellation")
                        claim_id(c.exchange_id,c.stream)
                        if x is not None and x.req is not None:correlate(c,x)
                        state=2 if x is not None and x.dispatched else 0
                        tombstones[c.stream]=c
                        if x is not None:
                            x.cancellation=c
                            terminate(c.stream,x)
                        emit(p.cancel_result(c.stream,c.exchange_id,c.head_hash,state))
                        continue
                    if x is None or x.req is None:raise p.ProtocolError("unknown control exchange")
                    if c.kind==p.BODY_READY:
                        correlate(c,x,response_hash=True)
                        if c.direction!=1 or not x.reply_head or x.ready_seen or not x.sent_head:
                            raise p.ProtocolError("unexpected BODY_READY")
                        x.ready_seen=True
                        if not x.terminal:x.sending=True
                    elif c.kind==p.RECEIVED:
                        correlate(c,x)
                        if not x.sent_end or x.receipt_seen or c.response_hash!=p.sha(x.reply_head):
                            raise p.ProtocolError("unexpected RECEIVED")
                        x.receipt_seen=True
                    elif c.kind==p.ERROR:
                        correlate(c,x,response_hash=True)
                        if c.direction!=1 or c.disposition!=2 or x.error_seen or not x.reply_head:
                            raise p.ProtocolError("invalid client ERROR")
                        x.error_seen=True
                        terminate(c.stream,x)
                    else:raise p.ProtocolError("unexpected client control")
                continue
            if event.kind=="StreamData":
                x=exchanges.get(event.stream)
                if x is None:raise p.ProtocolError("unknown exchange stream")
                if x.finished:raise p.ProtocolError("data after request FIN")
                if x.terminal and x.req is not None:
                    x.discarded+=len(event.data)
                    if x.discarded>profile.max_body+p.MAX_HEAD+4096:
                        raise p.ProtocolError("late exchange data exceeds bound")
                    continue
                for message in x.framer.feed(event.data):
                    if x.req is None:
                        x.req=p.parse_request(message,profile)
                        claim_id(x.req.exchange_id,event.stream)
                        x.deadline=x.opened+x.req.deadline_ms/1000
                        if x.cancellation is not None:
                            correlate(x.cancellation,x)
                            x.framer.buffer.clear()
                            continue
                        active=sum(y.reservation>0 for y in exchanges.values())
                        # Reserve both sides before granting upload capacity. Include
                        # mutable/immutable request copies and bounded frame copies.
                        need=2*x.req.length+2*profile.max_body+4*p.MAX_FRAME
                        if x.reject_code or active>=profile.max_active or reserved+need>max_buffer_bytes:
                            terminate(event.stream,x,x.reject_code or 9)
                            continue
                        x.reservation=need
                        reserved+=need
                        if time.monotonic()>=x.deadline:
                            terminate(event.stream,x,3)
                            continue
                        if x.req.length:
                            emit(p.ready(event.stream,x.req.exchange_id,0,x.req.head_hash),lambda x=x:setattr(x,"request_ready",True))
                        else:x.request_ready=True
                    elif x.terminal:
                        x.discarded+=len(message.raw)
                        if x.discarded>profile.max_body+p.MAX_HEAD+4096:
                            raise p.ProtocolError("late exchange data exceeds bound")
                    elif message.kind==p.DATA and not x.got_end:
                        expected=min(p.MAX_FRAME,x.req.length-len(x.req_body))
                        if not x.request_ready or len(message.payload)!=expected or expected<=0:
                            raise p.ProtocolError("noncanonical or unapproved request DATA")
                        x.req_body.extend(message.payload)
                    elif message.kind==p.END and not x.got_end:
                        if not x.request_ready:raise p.ProtocolError("request END before BODY_READY")
                        try:
                            if len(x.req_body)!=x.req.length or p.sha(x.req_body)!=x.req.digest:
                                raise p.ProtocolError("request body hash mismatch")
                            p.verify_end(message.payload,x.req.head_hash,bytes(x.req_body))
                        except p.ProtocolError:
                            terminate(event.stream,x,7)
                            continue
                        x.got_end=True
                    else:raise p.ProtocolError("unexpected request frame")
                continue
            if event.kind=="StreamFinished":
                if event.stream==1:
                    control.finish()
                    if any(not x.terminal for x in exchanges.values()):
                        raise p.ProtocolError("control ended with outstanding exchanges")
                    break
                x=exchanges.get(event.stream)
                if x is None or x.finished:raise p.ProtocolError("unexpected request FIN")
                x.finished=True
                if x.terminal:continue
                if not x.got_end:raise p.ProtocolError("request ended without END")
                x.framer.finish()
                if time.monotonic()>=x.deadline:
                    terminate(event.stream,x,3)
                    continue
                x.dispatched=True
                x.response,x.reply_head,x.reply_end=_handler_response(handlers,x.req,bytes(x.req_body),profile.max_body)
                x.req_body.clear()
                if time.monotonic()>=x.deadline:terminate(event.stream,x,3)
                continue
            if event.kind=="StreamReset":
                if event.stream==1:raise p.ProtocolError("control stream reset")
                x=exchanges.get(event.stream)
                if x is None:raise p.ProtocolError("unknown reset stream")
                x.finished=True
                terminate(event.stream,x)
                continue
            if event.kind=="Direct":raise p.ProtocolError("QLH1 forbids Direct messages")
    finally:
        for x in exchanges.values():release(x)
    try:connection.close()
    except RuntimeError:pass
    # QLS6 close drains queued bytes. A fixed one-second exit could truncate a
    # valid response under congestion; use the configured bounded idle budget.
    until=time.monotonic()+idle_seconds
    while connection.pending and time.monotonic()<until:
        connection.poll(min(until,time.monotonic()+.01))
    return completed
