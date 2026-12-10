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

"""Bounded static content with descriptor-relative no-follow path traversal."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
import hashlib
import mimetypes
import os
import stat

@dataclass(frozen=True)
class Response:
    status:int
    headers:tuple[tuple[str,str],...]
    body:bytes
    def with_head(self):
        # HEAD represents the selected resource but sends no body.
        headers=dict(self.headers)
        headers["content-length"]=str(len(self.body))
        return Response(self.status,tuple(sorted(headers.items())),b"")

def response(status:int,body:bytes=b"",mime="text/plain; charset=utf-8",extra=None)->Response:
    fields={"content-type":mime}
    if body: fields["content-length"]=str(len(body))
    if extra: fields.update(extra)
    return Response(status,tuple(sorted(fields.items())),body)

class Site:
    def __init__(self,root,index=("index.html","index.htm"),max_bytes=8_388_608):
        self.root=os.fspath(root)
        self.index=tuple(index)
        self.max_bytes=max_bytes
        if not os.path.isdir(self.root): raise ValueError("site root does not exist")

    def _open(self,path:str):
        if not path.startswith("/") or "\0" in path or "\\" in path:
            raise ValueError("invalid path")
        parts=[part for part in path.split("/") if part]
        if any(part.startswith(".") or part in (".","..") for part in parts):
            raise PermissionError("hidden or parent path")
        fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            for segment in parts:
                nxt=os.open(segment,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=nxt
            info=os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                for index in self.index:
                    if index.startswith(".") or "/" in index or "\\" in index:
                        raise ValueError("unsafe index")
                    try:
                        other=os.open(index,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                    except FileNotFoundError:
                        continue
                    os.close(fd);fd=other
                    path=path.rstrip("/")+"/"+index
                    break
                else: raise FileNotFoundError("index unavailable")
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise PermissionError("not a regular file")
            return fd,info,path
        except BaseException:
            os.close(fd);raise

    def resolve_for_handler(self,path:str):
        """Return an already-validated script path; caller still requires isolation."""
        fd,info,matched=self._open(path)
        os.close(fd)
        return os.path.join(self.root,matched.lstrip("/")),matched

    def read(self,path:str,method:str="GET",headers=())->Response:
        # Never leak dynamic source when a PHP/CGI runtime is absent or disabled.
        protected=(".php",".phtml",".phar",".cgi",".py",".rb",".pl",".sh",".rs",".pem",".key",".pub",".ini",".toml",".env",".sql",".sqlite",".db",".inc")
        if path.lower().endswith(protected):
            return response(404,b"Not Found")
        try:
            fd,info,name=self._open(path)
        except (FileNotFoundError,NotADirectoryError):
            return response(404,b"Not Found")
        except (PermissionError,ValueError,OSError):
            return response(403,b"Forbidden")
        try:
            if info.st_size>self.max_bytes:
                return response(413,b"Resource exceeds configured QLHttp body cap")
            digest=hashlib.sha256()
            data=bytearray()
            while len(data)<info.st_size:
                piece=os.read(fd,min(65536,info.st_size-len(data)))
                if not piece: break
                digest.update(piece);data.extend(piece)
            after=os.fstat(fd)
            if len(data)!=info.st_size or (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
                return response(409,b"Resource changed while reading")
        finally:
            os.close(fd)
        etag='"'+digest.hexdigest()+'"'
        mime=mimetypes.guess_type(name)[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript","application/json"):
            mime+="; charset=utf-8"
        last=format_datetime(datetime.fromtimestamp(info.st_mtime,timezone.utc),usegmt=True)
        req=dict(headers)
        extra={"etag":etag,"last-modified":last,"cache-control":"no-cache","accept-ranges":"none"}
        if req.get("if-none-match")==etag:
            return Response(304,tuple(sorted(extra.items())),b"")
        if "if-modified-since" in req and "if-none-match" not in req:
            try:
                date=parsedate_to_datetime(req["if-modified-since"])
                if date.tzinfo and info.st_mtime<=date.timestamp()+1:
                    return Response(304,tuple(sorted(extra.items())),b"")
            except (ValueError,TypeError,OverflowError):pass
        extra["content-length"]=str(len(data))
        if method=="HEAD":
            return Response(200,tuple(sorted({"content-type":mime,**extra}.items())),b"")
        return response(200,bytes(data),mime,extra)
