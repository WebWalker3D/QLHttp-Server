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

"""Verified QLH1 RAW client with explicit uploads and reusable sequential requests.

The connection stays on its creating thread. This client does not retry, follow
redirects, keep a cookie jar or expose incomplete response bytes.
"""
from collections import deque
import math
import time
from . import protocol as p


class RemoteError(p.ProtocolError):
    """An authenticated server decision, preserving dispatch uncertainty."""
    def __init__(self,code,disposition):
        self.code,self.disposition=code,disposition
        state={0:"not dispatched",1:"dispatched",2:"unknown"}[disposition]
        super().__init__(f"QLH1 remote error {code}: {state}")


class Client:
    def __init__(self,connection,profile:p.Profile,*,_flush_receipt=True):
        self.connection,self.profile=connection,profile
        self._flush_receipt=_flush_receipt
        self.control=p.Framer()
        self.events=deque()
        self.started=False
        self.draining=False
        self.cutoff=None
        self.failed=False
        self.controls=0
        self.completed={}

    def _poll(self,deadline):
        if self.events:return self.events.popleft()
        return self.connection.poll(min(deadline,time.monotonic()+.01))

    def _write(self,stream,raw,deadline):
        while time.monotonic()<deadline:
            try:
                self.connection.write_stream(stream,raw)
                return
            except BufferError:
                event=self.connection.poll(min(deadline,time.monotonic()+.01))
                if event is not None:
                    if event.kind=="Closed":raise p.ProtocolError("connection closed under backpressure")
                    self.events.append(event)
                    if len(self.events)>4096:raise p.ProtocolError("pending event budget exhausted")
        raise TimeoutError("QLHttp enqueue deadline")

    def _messages(self,data):
        messages=self.control.feed(data)
        self.controls+=len(messages)
        if self.controls>1024:raise p.ProtocolError("control frame budget exhausted")
        return messages

    def _drain(self,c):
        if self.cutoff is not None:raise p.ProtocolError("duplicate DRAIN")
        self.cutoff=c.stream
        self.draining=True

    def _idle_event(self,event):
        if event.kind=="StreamData" and event.stream==1:
            for message in self._messages(event.data):
                c=p.parse_control(message)
                if c.kind==p.DRAIN:self._drain(c)
                elif c.kind in (p.ERROR,p.CANCEL_RESULT) and c.stream in self.completed:
                    req,reply_hash=self.completed[c.stream]
                    if c.exchange_id!=req.exchange_id or c.head_hash!=req.head_hash:
                        raise p.ProtocolError("late control does not match completed exchange")
                    # A verified response remains valid; a later report cannot
                    # turn it into an instruction to retry side effects.
                else:raise p.ProtocolError("unexpected idle control")
        elif event.kind in ("Closed","StreamFinished"):
            if event.kind=="StreamFinished" and event.stream!=1:
                raise p.ProtocolError("unexpected idle FIN")
            self.draining=True
        else:raise p.ProtocolError("unexpected idle event")

    def _start(self,deadline):
        if self.started:
            while self.events:
                self._idle_event(self.events.popleft())
            while True:
                # QLS6 does no IO for an already-expired deadline. A positive
                # millisecond budget also delivers pending DRAIN before OPEN.
                event=self.connection.poll(min(deadline,time.monotonic()+.001))
                if event is None:break
                self._idle_event(event)
            return
        control=self.connection.open_stream(0)
        if control!=1:raise p.ProtocolError("expected control stream ID 1")
        hi=p.hello(self.profile)
        self._write(1,hi,deadline)
        while time.monotonic()<deadline:
            event=self._poll(deadline)
            if event is None:continue
            if event.kind=="StreamData" and event.stream==1:
                messages=self._messages(event.data)
                if messages:
                    if len(messages)!=1:raise p.ProtocolError("unexpected setup controls")
                    p.parse_welcome(messages[0].raw,self.profile,p.sha(hi))
                    self.control.finish()
                    self.started=True
                    return
            else:raise p.ProtocolError("unexpected event during QLH1 setup")
        raise TimeoutError("QLHttp setup deadline")

    def _best_effort_cancel(self,stream,req,finished):
        try:
            self.connection.write_stream(1,p.cancel(stream,req.exchange_id,req.head_hash,3))
            if not finished:self.connection.reset_stream(stream,3)
            # A bounded cleanup grace lets the queued cancellation actually
            # reach the carrier after the request's deadline has expired.
            until=time.monotonic()+.05
            while self.connection.pending and time.monotonic()<until:
                self.connection.poll(min(until,time.monotonic()+.01))
        except (OSError,RuntimeError,ValueError,BufferError):pass

    def _receipt(self,stream,req,reply_hash,deadline):
        self.completed[stream]=(req,reply_hash)
        # Response verification has already succeeded. Receipt or close loss
        # must not revoke success or trigger an application retry.
        try:
            until=min(deadline,time.monotonic()+.25)
            self._write(1,p.received(stream,req.exchange_id,req.head_hash,reply_hash),until)
            flush=getattr(self.connection,"poll_until_flushed",None)
            while time.monotonic()<until and (self.connection.pending or self.events):
                event=self.events.popleft() if self.events else (
                    flush(until) if flush and self._flush_receipt and not self.draining else self._poll(until))
                if event is not None:self._idle_event(event)
                if self.connection.closed:break
        except (OSError,RuntimeError,ValueError,BufferError):
            self.failed=True

    def request(self,target:str,method="GET",body:bytes=b"",fields=(),timeout=30):
        if not isinstance(timeout,(int,float)) or isinstance(timeout,bool) or not math.isfinite(timeout) or not 0<timeout<=300:
            raise ValueError("request timeout must be in 0..300 seconds")
        if self.failed or self.draining:raise p.ProtocolError("session must be reconnected explicitly")
        deadline=time.monotonic()+timeout
        if type(body) is not bytes or len(body)>self.profile.max_body:
            raise p.ProtocolError("request body exceeds selected limit")
        raw=p.request_head(method,target,body,fields,deadline_ms=max(1,min(self.profile.deadline_ms,int(timeout*1000))))
        req=p.parse_request(p.Framer().feed(raw)[0],self.profile)
        try:
            self._start(min(deadline,time.monotonic()+5))
            if self.draining:raise p.ProtocolError("server stopped admitting requests")
            stream=self.connection.open_stream(1)
        except BaseException:
            self.failed=True
            raise
        if not 3<=stream<=255 or stream%2!=1:raise p.ProtocolError("invalid exchange stream")
        framing=p.Framer()
        reply=None
        response_body=bytearray()
        upload_ready=not body
        ready_seen=False
        sent=0
        sent_end=False
        saw_end=False
        status=None
        response_fields=()
        request_end=p.end(req.head_hash,body)
        try:
            self._write(stream,raw,deadline)
            while time.monotonic()<deadline:
                if upload_ready and not sent_end:
                    if sent<len(body):
                        part=body[sent:sent+p.MAX_FRAME]
                        if self._try_write(stream,p.frame(p.DATA,part)):sent+=len(part)
                    if sent==len(body) and self._try_write(stream,request_end):
                        self.connection.finish_stream(stream)
                        sent_end=True
                event=self._poll(deadline)
                if event is None:continue
                if event.kind=="StreamData" and event.stream==1:
                    for message in self._messages(event.data):
                        c=p.parse_control(message)
                        if c.kind==p.DRAIN:
                            self._drain(c)
                            if stream>c.stream:raise RemoteError(9,0)
                            continue
                        if c.stream!=stream or c.exchange_id!=req.exchange_id or c.head_hash!=req.head_hash:
                            raise p.ProtocolError("control does not match request")
                        if c.kind==p.BODY_READY:
                            if c.direction!=0 or ready_seen or not body:raise p.ProtocolError("unexpected request BODY_READY")
                            ready_seen=upload_ready=True
                        elif c.kind==p.ERROR:
                            if c.direction!=0:raise p.ProtocolError("unexpected server error direction")
                            raise RemoteError(c.code,c.disposition)
                        else:raise p.ProtocolError("unexpected server control")
                elif event.kind=="StreamData" and event.stream==stream:
                    for message in framing.feed(event.data):
                        if reply is None:
                            status,disposition,length,digest,response_fields=p.parse_response(message,req)
                            if length>self.profile.max_body:raise p.ProtocolError("response exceeds selected limit")
                            if disposition==0:
                                if not sent_end:self.connection.reset_stream(stream,4)
                                sent_end=True
                            elif not sent_end:raise p.ProtocolError("dispatched response before complete request")
                            reply=message
                            if length:self._write(1,p.ready(stream,req.exchange_id,1,p.sha(message.raw)),deadline)
                        elif message.kind==p.DATA and not saw_end:
                            expected=min(p.MAX_FRAME,length-len(response_body))
                            if expected<=0 or len(message.payload)!=expected:
                                raise p.ProtocolError("noncanonical response DATA")
                            response_body.extend(message.payload)
                        elif message.kind==p.END and not saw_end:
                            if len(response_body)!=length or p.sha(response_body)!=digest:
                                raise p.ProtocolError("response hash mismatch")
                            p.verify_end(message.payload,p.sha(reply.raw),bytes(response_body))
                            saw_end=True
                        else:raise p.ProtocolError("unexpected response frame")
                elif event.kind=="StreamFinished" and event.stream==stream:
                    if reply is None or not saw_end:raise p.ProtocolError("truncated QLHttp response")
                    framing.finish()
                    result=(status,response_fields,bytes(response_body))
                    self._receipt(stream,req,p.sha(reply.raw),deadline)
                    return result
                elif event.kind in ("Closed","StreamReset"):
                    raise p.ProtocolError("connection ended before verified response; effects unconfirmed")
                else:raise p.ProtocolError("unexpected QLH1 transport event")
            raise TimeoutError("QLHttp request deadline; remote effects unconfirmed")
        except TimeoutError:
            self.failed=True
            self._best_effort_cancel(stream,req,sent_end)
            raise
        except RemoteError:
            self.failed=True
            if not sent_end:
                try:
                    self.connection.reset_stream(stream,4)
                    self.connection.poll(time.monotonic()+.001)
                except (OSError,RuntimeError,ValueError,BufferError):pass
            raise
        except BaseException:
            self.failed=True
            raise

    def _try_write(self,stream,raw):
        try:
            self.connection.write_stream(stream,raw)
            return True
        except BufferError:return False


def fetch(connection,profile:p.Profile,target:str,method="GET",timeout=30,*,body:bytes=b"",fields=()):
    """One verified exchange; use Client for several requests on one session."""
    # A one-shot caller can release its carrier as soon as this returns.
    # Keep the existing bounded polling handoff for peer close traffic.
    return Client(connection,profile,_flush_receipt=False).request(target,method,body,fields,timeout)
