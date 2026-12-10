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

"""Reference QLH1 GET client for known, pinned QLS6 peers."""
import time
from . import protocol as p

def fetch(connection,profile:p.Profile,target:str,method="GET",timeout=30):
    end=time.monotonic()+timeout
    control=connection.open_stream(0)
    if control!=1:raise p.ProtocolError("expected control stream ID 1")
    hi=p.hello(profile)
    connection.write_stream(control,hi)
    greeting=p.Framer()
    while time.monotonic()<end:
        event=connection.poll(min(end,time.monotonic()+.01))
        if event is None:continue
        if event.kind=="StreamData" and event.stream==1:
            items=greeting.feed(event.data)
            if items:
                if len(items)!=1:raise p.ProtocolError("bad setup response")
                p.parse_welcome(items[0].raw,profile,p.sha(hi))
                break
        elif event.kind in ("Closed","StreamReset"):
            raise p.ProtocolError("connection closed during setup")
    else:raise TimeoutError("QLHttp setup timeout")
    sid=connection.open_stream(0)
    raw=p.request_head(method,target)
    from .protocol import Framer
    req=p.parse_request(Framer().feed(raw)[0],profile)
    connection.write_stream(sid,raw+p.end(p.sha(raw),b""))
    connection.finish_stream(sid)
    framing=p.Framer()
    head=None;body=bytearray();saw_end=False;saw_fin=False;status=None;fields=()
    while time.monotonic()<end:
        event=connection.poll(min(end,time.monotonic()+.01))
        if event is None:continue
        if event.kind=="StreamData" and event.stream==sid:
            for msg in framing.feed(event.data):
                if head is None:
                    if msg.kind!=p.RESPONSE_HEAD:raise p.ProtocolError("missing response head")
                    status,disposition,length,digest,fields=p.parse_response(msg,req)
                    if length>profile.max_body:raise p.ProtocolError("body too large")
                    head=msg
                    if length:
                        connection.write_stream(control,p.ready(sid,req.exchange_id,1,p.sha(msg.raw)))
                elif msg.kind==p.DATA and not saw_end:
                    body.extend(msg.payload)
                    if len(body)>length:raise p.ProtocolError("response overflow")
                elif msg.kind==p.END and not saw_end:
                    if len(body)!=length or p.sha(body)!=digest:raise p.ProtocolError("response hash mismatch")
                    p.verify_end(msg.payload,p.sha(head.raw),bytes(body))
                    saw_end=True
                else:raise p.ProtocolError("unexpected response record")
        elif event.kind=="StreamFinished" and event.stream==sid:
            if head is None or not saw_end:raise p.ProtocolError("truncated QLHttp response")
            framing.finish()
            saw_fin=True
            break
        elif event.kind in ("Closed","StreamReset"):
            raise p.ProtocolError("connection closed before verified response")
    if not saw_fin:raise TimeoutError("QLHttp response deadline")
    return status,fields,bytes(body)
