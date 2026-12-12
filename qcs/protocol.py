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

"""Strict subset of proposed QLH1. All bytes on the wire are canonical.

This is a separately evolving reference implementation. The current QL core
provides QLS6, not QLH1; these parsers do not modify the QLS6 security layer.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
import struct
from urllib.parse import unquote_to_bytes

MAGIC = b"QLH1"
SERVICE = b"quantum-leap/qlhttp/v1"
HELLO, WELCOME, REQUEST_HEAD, RESPONSE_HEAD, DATA, END = 1, 2, 0x10, 0x11, 0x12, 0x13
BODY_READY, ERROR, CANCEL, CANCEL_RESULT, RECEIVED, DRAIN = 0x20, 0x21, 0x22, 0x23, 0x24, 0x25
KINDS = {HELLO, WELCOME, REQUEST_HEAD, RESPONSE_HEAD, DATA, END, BODY_READY, ERROR, CANCEL, CANCEL_RESULT, RECEIVED, DRAIN}
HEADER = struct.Struct("!4sBBHI")
BODY = struct.Struct("!BQQ32sQ32s")
LIMITS = struct.Struct("!HIIHHI")
MAX_LOGICAL = 16_777_216
MAX_ENCODED = 17_825_792
MAX_HEAD = 32_768
MAX_FRAME = 65_536
FIELD_NAME = re.compile(rb"^[a-z0-9!#$%&'*+.^_\x60|~-]+$")
SERVICE_NAME = re.compile(rb"^[a-z0-9][a-z0-9._/-]{0,63}$")
AUTHORITY = re.compile(rb"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?:[1-9][0-9]{0,4}$")
FORBIDDEN = frozenset({"host","connection","proxy-connection","keep-alive","upgrade","transfer-encoding","te","trailer","expect"})
HEX = b"0123456789ABCDEF"
EMPTY_HASH = hashlib.sha256(b"").digest()
ABSENT = b"\0" * 32

class ProtocolError(ValueError):
    pass

def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()

def _lp8(value: bytes) -> bytes:
    if not 0 < len(value) <= 255:
        raise ProtocolError("invalid lp8 size")
    return bytes([len(value)]) + value

def _lp16(value: bytes) -> bytes:
    if not 0 < len(value) <= 65535:
        raise ProtocolError("invalid lp16 size")
    return struct.pack("!H",len(value)) + value

def _read_lp(data: bytes, at: int, count: int) -> tuple[bytes,int]:
    if at + count > len(data):
        raise ProtocolError("truncated length")
    n = data[at] if count == 1 else struct.unpack_from("!H",data,at)[0]
    at += count
    if n == 0 or at + n > len(data):
        raise ProtocolError("invalid length")
    return data[at:at+n], at+n

def frame(kind: int, data: bytes = b"") -> bytes:
    if kind not in KINDS or not isinstance(data,bytes):
        raise ProtocolError("invalid frame")
    bound = MAX_FRAME if kind == DATA else MAX_HEAD if kind in (REQUEST_HEAD, RESPONSE_HEAD) else 1024
    if len(data) > bound or kind == DATA and not data:
        raise ProtocolError("frame exceeds bound")
    return HEADER.pack(MAGIC,kind,0,0,len(data)) + data

@dataclass(frozen=True)
class Frame:
    kind: int
    payload: bytes
    raw: bytes

class Framer:
    def __init__(self):
        self.buffer = bytearray()
    def feed(self, chunk: bytes) -> list[Frame]:
        if not isinstance(chunk,bytes) or len(chunk) > MAX_FRAME + MAX_HEAD:
            raise ProtocolError("invalid stream chunk")
        self.buffer.extend(chunk)
        result=[]
        while len(self.buffer) >= HEADER.size:
            magic,kind,flags,reserved,n = HEADER.unpack_from(self.buffer)
            bound = MAX_FRAME if kind == DATA else MAX_HEAD if kind in (REQUEST_HEAD, RESPONSE_HEAD) else 1024
            if magic != MAGIC or kind not in KINDS or flags or reserved or n > bound or kind == DATA and n == 0:
                raise ProtocolError("invalid QLH1 framing")
            if len(self.buffer) < HEADER.size + n:
                break
            raw = bytes(self.buffer[:HEADER.size+n])
            del self.buffer[:HEADER.size+n]
            result.append(Frame(kind,raw[HEADER.size:],raw))
        if len(self.buffer) > max(MAX_HEAD, MAX_FRAME) + HEADER.size:
            raise ProtocolError("unbounded partial frame")
        return result
    def finish(self):
        if self.buffer:
            raise ProtocolError("incomplete QLH1 frame")

@dataclass(frozen=True)
class Profile:
    authority: str
    service: str
    scope_id: bytes
    max_body: int = 8_388_608
    max_active: int = 4
    deadline_ms: int = 30_000
    def __post_init__(self):
        if (not isinstance(self.authority,str) or not isinstance(self.service,str) or
            type(self.scope_id) is not bytes or len(self.scope_id)!=32 or
            any(type(value) is not int for value in (self.max_active,self.max_body,self.deadline_ms))):
            raise ProtocolError("invalid profile types")
        try:
            authority=self.authority.encode("ascii")
            service=self.service.encode("ascii")
        except UnicodeError as error:
            raise ProtocolError("non-ASCII authority or service") from error
        if not AUTHORITY.fullmatch(authority):
            raise ProtocolError("invalid canonical authority")
        host,port=authority.rsplit(b":",1)
        if len(authority) > 259 or int(port) > 65535 or any(len(x)>63 or not x or x[0]==45 or x[-1]==45 for x in host.split(b".")):
            raise ProtocolError("invalid authority host")
        if not SERVICE_NAME.fullmatch(service) or len(self.scope_id)!=32:
            raise ProtocolError("invalid application service or scope")
        if not 1 <= self.max_active <= 16 or not 1 <= self.max_body <= MAX_LOGICAL or not 1 <= self.deadline_ms <= 300_000:
            raise ProtocolError("invalid negotiated bounds")
    @property
    def context(self) -> bytes:
        return sha(b"QLHttp/application\0" + b"\0\x01" + _lp8(SERVICE) +
                   _lp8(self.service.encode("ascii")) + _lp16(self.authority.encode("ascii")) + self.scope_id)
    @property
    def limits(self) -> bytes:
        return LIMITS.pack(self.max_active,self.max_body,self.max_body+1_048_576,16_384,0,self.deadline_ms)

def hello(profile: Profile, nonce: bytes | None = None) -> bytes:
    nonce = os.urandom(16) if nonce is None else nonce
    if len(nonce)!=16: raise ProtocolError("invalid nonce")
    return frame(HELLO, b"\0\x01"+nonce+profile.context+_lp8(profile.service.encode("ascii"))+
                 _lp16(profile.authority.encode("ascii"))+profile.scope_id+profile.limits)

def _hello_parts(raw: bytes):
    obj=Framer().feed(raw)
    if len(obj)!=1 or obj[0].raw!=raw or obj[0].kind!=HELLO:
        raise ProtocolError("invalid hello framing")
    data=obj[0].payload
    if len(data) < 2+16+32+1+2+32+LIMITS.size or data[:2]!=b"\0\x01":
        raise ProtocolError("bad hello")
    at=50
    service,at=_read_lp(data,at,1)
    authority,at=_read_lp(data,at,2)
    return data, service, authority, at


def hello_authority(raw: bytes) -> bytes:
    return _hello_parts(raw)[2]


def parse_hello(raw: bytes, profile: Profile):
    data, service, authority, at = _hello_parts(raw)
    if (service != profile.service.encode() or authority != profile.authority.encode() or
        data[18:50]!=profile.context or data[at:at+32]!=profile.scope_id or
        data[at+32:]!=profile.limits):
        raise ProtocolError("hello service, authority or limits mismatch")
    return sha(raw)

def welcome(profile: Profile, hello_hash: bytes, nonce: bytes|None = None) -> bytes:
    if len(hello_hash)!=32: raise ProtocolError("bad hello hash")
    nonce = os.urandom(16) if nonce is None else nonce
    if len(nonce)!=16: raise ProtocolError("bad nonce")
    return frame(WELCOME,b"\0\x01"+nonce+profile.context+hello_hash+profile.limits)

def parse_welcome(raw: bytes, profile: Profile, hello_hash: bytes):
    objs=Framer().feed(raw)
    if (len(objs)!=1 or objs[0].raw!=raw or objs[0].kind!=WELCOME or
        objs[0].payload[:2]!=b"\0\x01" or len(objs[0].payload)!=2+16+32+32+LIMITS.size or
        objs[0].payload[18:50]!=profile.context or objs[0].payload[50:82]!=hello_hash or
        objs[0].payload[82:]!=profile.limits):
        raise ProtocolError("bad QLH1 welcome")

def fields_encode(fields: tuple[tuple[str,str],...], *, response=False) -> bytes:
    if len(fields)>64: raise ProtocolError("too many fields")
    out=bytearray(struct.pack("!H",len(fields)))
    previous=None
    for name,value in fields:
        if not isinstance(name,str) or not isinstance(value,str):
            raise ProtocolError("fields must contain text")
        try: nb=name.encode("ascii"); vb=value.encode("ascii")
        except UnicodeError as e: raise ProtocolError("non-ASCII field") from e
        if (not FIELD_NAME.fullmatch(nb) or len(nb)>64 or name in FORBIDDEN or
            len(vb)>8192 or vb.strip(b" ")!=vb or any(b<32 or b>126 for b in vb)):
            raise ProtocolError("invalid field")
        if name in ("content-encoding","accept-encoding") and value!="identity":
            raise ProtocolError("only identity content coding is supported")
        if name=="content-length" and not re.fullmatch(r"0|[1-9][0-9]{0,19}",value):
            raise ProtocolError("noncanonical content-length")
        if previous is not None and (nb<previous or nb==previous and not(response and name=="set-cookie")):
            raise ProtocolError("field names not canonical")
        previous=nb
        out.extend(bytes([len(nb)]));out.extend(nb);out.extend(struct.pack("!H",len(vb)));out.extend(vb)
    if len(out)>16_384: raise ProtocolError("field section too large")
    return bytes(out)

def fields_decode(data:bytes,at:int,*,response=False) -> tuple[tuple[tuple[str,str],...],int]:
    start=at
    if at+2>len(data): raise ProtocolError("truncated field count")
    n=struct.unpack_from("!H",data,at)[0];at+=2
    if n>64: raise ProtocolError("too many fields")
    result=[]
    for _ in range(n):
        name,at=_read_lp(data,at,1)
        if at+2>len(data): raise ProtocolError("truncated field value")
        length=struct.unpack_from("!H",data,at)[0];at+=2
        if length>8192 or at+length>len(data): raise ProtocolError("invalid field length")
        value=data[at:at+length];at+=length
        try:
            result.append((name.decode("ascii","strict"),value.decode("ascii","strict")))
        except UnicodeError as error:
            raise ProtocolError("non-ASCII field") from error
    if fields_encode(tuple(result),response=response)!=data[start:at]:
        raise ProtocolError("noncanonical fields")
    return tuple(result),at

def target_decode(value: bytes) -> tuple[str,str]:
    if value==b"*":
        return "*",""
    if len(value)>8192 or not value.startswith(b"/") or value.startswith(b"//") or b"#" in value or b"\\" in value:
        raise ProtocolError("invalid origin-form target")
    if any(b<33 or b>126 for b in value): raise ProtocolError("non-ASCII target")
    path,_,query=value.partition(b"?")
    for match in re.finditer(rb"%",path):
        i=match.start()
        if i+2>=len(path) or path[i+1] not in HEX or path[i+2] not in HEX:
            raise ProtocolError("noncanonical percent escape")
        c=int(path[i+1:i+3],16)
        if c<32 or c==127 or c in (47,92) or c in b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~":
            raise ProtocolError("encoded delimiter or unreserved character")
    for piece in query.split(b"%")[1:]:
        if len(piece)<2 or piece[0] not in HEX or piece[1] not in HEX:
            raise ProtocolError("bad query escape")
        if int(piece[:2],16) in (0,10,13):
            raise ProtocolError("encoded query control")
    try: decoded=unquote_to_bytes(path).decode("utf-8","strict")
    except UnicodeError as e: raise ProtocolError("bad path UTF-8") from e
    if any(seg in (".","..") for seg in decoded.split("/")):
        raise ProtocolError("path traversal")
    return decoded,query.decode("ascii")

def body_decl(data:bytes) -> bytes:
    if type(data) is not bytes or len(data)>MAX_LOGICAL:
        raise ProtocolError("invalid RAW body")
    return BODY.pack(0,len(data),len(data),sha(data),0,ABSENT)

def parse_body(data:bytes,at:int):
    if at+BODY.size>len(data):raise ProtocolError("missing body")
    enc,logical,encoded,digest,basis_len,basis_hash=BODY.unpack_from(data,at)
    if (enc!=0 or logical!=encoded or logical>MAX_LOGICAL or basis_len or basis_hash!=ABSENT):
        raise ProtocolError("only bounded RAW bodies supported by this QLH1 subset")
    if logical==0 and digest!=EMPTY_HASH:
        raise ProtocolError("invalid empty-body hash")
    return (logical,digest),at+BODY.size

@dataclass(frozen=True)
class Request:
    exchange_id:bytes
    method:str
    path:str
    query:str
    deadline_ms:int
    length:int
    digest:bytes
    fields:tuple[tuple[str,str],...]
    head_hash:bytes
    target:str=""

def request_head(method:str,target:str,body:bytes=b"",fields:tuple=(),exchange_id:bytes|None=None,deadline_ms:int=30000)->bytes:
    exchange_id=os.urandom(16) if exchange_id is None else exchange_id
    if len(exchange_id)!=16 or not any(exchange_id) or not 1<=deadline_ms<=300000:
        raise ProtocolError("invalid exchange")
    name=method.encode("ascii");path=target.encode("ascii")
    if not re.fullmatch(rb"[A-Z]{1,16}",name) or len(path)>8192:
        raise ProtocolError("invalid method or target")
    target_decode(path)
    if target=="*" and method!="OPTIONS":
        raise ProtocolError("asterisk target is only valid for OPTIONS")
    if method in ("GET","HEAD","DELETE","OPTIONS") and body:
        raise ProtocolError("method cannot have request body")
    if "content-length" in dict(fields) and dict(fields)["content-length"]!=str(len(body)):
        raise ProtocolError("mismatched content-length")
    return frame(REQUEST_HEAD,exchange_id+_lp8(name)+_lp16(path)+struct.pack("!I",deadline_ms)+
                 body_decl(body)+b"\0"+struct.pack("!Q",0)+ABSENT+fields_encode(tuple(sorted(fields,key=lambda item:item[0]))))

def parse_request(head:Frame,profile:Profile)->Request:
    if head.kind!=REQUEST_HEAD or len(head.payload)<16+1+2+4+BODY.size+1+8+32+2:
        raise ProtocolError("bad request HEAD")
    data=head.payload;exchange_id=data[:16]
    if not any(exchange_id):raise ProtocolError("zero exchange id")
    at=16
    method,at=_read_lp(data,at,1)
    target,at=_read_lp(data,at,2)
    if not re.fullmatch(rb"[A-Z]{1,16}",method):
        raise ProtocolError("bad request method")
    if at+4>len(data):raise ProtocolError("missing deadline")
    deadline=struct.unpack_from("!I",data,at)[0];at+=4
    (length,digest),at=parse_body(data,at)
    if at+1+8+32>len(data):raise ProtocolError("missing response offer")
    if data[at:at+1+8+32]!=b"\0"+b"\0"*8+ABSENT:
        raise ProtocolError("unsupported QSH6 response offer")
    at+=41
    fields,at=fields_decode(data,at)
    if at!=len(data) or deadline>profile.deadline_ms or not deadline or length>profile.max_body:
        raise ProtocolError("invalid body limit/deadline")
    p,q=target_decode(target)
    m=method.decode("ascii")
    if p=="*" and m!="OPTIONS":
        raise ProtocolError("asterisk target is only valid for OPTIONS")
    if m in ("GET","HEAD","DELETE","OPTIONS") and length:
        raise ProtocolError("body not allowed")
    values=dict(fields)
    if "content-length" in values and values["content-length"]!=str(length):
        raise ProtocolError("mismatched content-length")
    return Request(exchange_id,m,p,q,deadline,length,digest,fields,sha(head.raw),target.decode("ascii"))

def _response_contract(req:Request,status:int,length:int,fields:tuple,disposition:int):
    if type(status) is not int or not 200<=status<=599 or disposition not in (0,1):
        raise ProtocolError("invalid response status")
    if disposition==0 and (status<400 or length):
        raise ProtocolError("invalid not-dispatched response")
    if (req.method=="HEAD" or status in (204,205,304)) and length:
        raise ProtocolError("body forbidden for this response")
    value=dict(fields).get("content-length")
    if status==204 and value is not None:
        raise ProtocolError("content-length forbidden on 204")
    if value is not None and req.method!="HEAD" and status!=304 and value!=str(length):
        raise ProtocolError("mismatched response content-length")

def response_head(req:Request,status:int,body:bytes,fields:tuple[tuple[str,str],...],disposition:int=1)->bytes:
    _response_contract(req,status,len(body),fields,disposition)
    return frame(RESPONSE_HEAD,req.exchange_id+req.head_hash+struct.pack("!HB",status,disposition)+
                 body_decl(body)+fields_encode(tuple(sorted(fields,key=lambda item:item[0])),response=True))

def parse_response(head:Frame,req:Request)->tuple[int,int,int,bytes,tuple]:
    if head.kind!=RESPONSE_HEAD or len(head.payload)<16+32+3+BODY.size+2:
        raise ProtocolError("invalid response")
    p=head.payload
    if p[:16]!=req.exchange_id or p[16:48]!=req.head_hash:
        raise ProtocolError("response does not bind to request")
    status,disposition=struct.unpack_from("!HB",p,48)
    if not 200<=status<=599 or disposition not in (0,1):
        raise ProtocolError("invalid response status")
    (length,digest),at=parse_body(p,51)
    fields,at=fields_decode(p,at,response=True)
    if at!=len(p):
        raise ProtocolError("trailing response bytes")
    _response_contract(req,status,length,fields,disposition)
    return status,disposition,length,digest,fields

def end(head_hash:bytes,body:bytes)->bytes:
    return frame(END,head_hash+struct.pack("!Q",len(body))+sha(body))

def verify_end(payload:bytes,head_hash:bytes,body:bytes):
    if payload!=head_hash+struct.pack("!Q",len(body))+sha(body):
        raise ProtocolError("END does not match verified body")

def ready(stream:int,exchange:bytes,direction:int,head_hash:bytes)->bytes:
    return _control_frame(BODY_READY,stream,exchange+bytes([direction])+head_hash)


@dataclass(frozen=True)
class Control:
    kind:int
    stream:int
    exchange_id:bytes=b""
    head_hash:bytes=b""
    response_hash:bytes=b""
    direction:int=0
    code:int=0
    disposition:int=0


def parse_control(message:Frame)->Control:
    """Validate every control byte before the caller correlates its reference."""
    sizes={BODY_READY:57,ERROR:60,CANCEL:58,CANCEL_RESULT:57,RECEIVED:88,DRAIN:10}
    kind,data=message.kind,message.payload
    if kind not in sizes or len(data)!=sizes[kind]:
        raise ProtocolError("invalid control layout")
    stream=int.from_bytes(data[:8],"big")
    if kind==DRAIN:
        code=int.from_bytes(data[8:],"big")
        if stream!=0 and not (3<=stream<=255 and stream%2) or code not in (0,3,9):
            raise ProtocolError("invalid DRAIN")
        return Control(kind,stream,code=code)
    if not (3<=stream<=255 and stream%2) or not any(data[8:24]):
        raise ProtocolError("invalid control reference")
    exchange=data[8:24]
    if kind in (BODY_READY,ERROR):
        direction=data[24]
        if direction not in (0,1):raise ProtocolError("invalid body direction")
        code=int.from_bytes(data[57:59],"big") if kind==ERROR else 0
        disposition=data[59] if kind==ERROR else 0
        if kind==ERROR and (not 1<=code<=11 or disposition not in (0,1,2)):
            raise ProtocolError("invalid ERROR code or disposition")
        return Control(kind,stream,exchange,data[25:57],direction=direction,code=code,disposition=disposition)
    head_hash=data[24:56]
    if kind==RECEIVED:
        return Control(kind,stream,exchange,head_hash,data[56:88])
    if kind==CANCEL:
        code=int.from_bytes(data[56:58],"big")
        if code not in (3,4):raise ProtocolError("invalid cancellation reason")
        return Control(kind,stream,exchange,head_hash,code=code)
    state=data[56]
    if state not in (0,1,2,3):raise ProtocolError("invalid cancellation state")
    return Control(kind,stream,exchange,head_hash,disposition=state)


def _control_frame(kind:int,stream:int,tail:bytes)->bytes:
    if type(stream) is not int or not 0<=stream<=255:
        raise ProtocolError("invalid control stream")
    raw=frame(kind,struct.pack("!Q",stream)+tail)
    parse_control(Frame(kind,raw[HEADER.size:],raw))
    return raw


def received(stream:int,exchange:bytes,request_hash:bytes,response_hash:bytes)->bytes:
    return _control_frame(RECEIVED,stream,exchange+request_hash+response_hash)


def error(stream:int,exchange:bytes,direction:int,head_hash:bytes,code:int,disposition:int)->bytes:
    return _control_frame(ERROR,stream,exchange+bytes([direction])+head_hash+struct.pack("!HB",code,disposition))


def cancel(stream:int,exchange:bytes,head_hash:bytes,reason:int=4)->bytes:
    return _control_frame(CANCEL,stream,exchange+head_hash+struct.pack("!H",reason))


def cancel_result(stream:int,exchange:bytes,head_hash:bytes,state:int)->bytes:
    return _control_frame(CANCEL_RESULT,stream,exchange+head_hash+bytes([state]))


def drain(last_stream:int,reason:int=0)->bytes:
    return _control_frame(DRAIN,last_stream,struct.pack("!H",reason))
