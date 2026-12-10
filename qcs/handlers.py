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

"""Optional CGI and PHP-CGI execution; no PHP-FPM or shell command strings.

PHP support requires an explicitly bundled executable. CGI routes are disabled
unless configured. Run this server under a dedicated, restricted OS identity.
"""
from __future__ import annotations
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import time
from .site import Response,response
from .protocol import fields_encode,ProtocolError

MAX_CGI_HEADER=16384
TIMEOUT=5.0

class Handlers:
    def __init__(self,site,*,php_cgi:Path|None=None,cgi_dir:str|None=None,timeout=TIMEOUT,authority="localhost:443"):
        self.site,self.php_cgi,self.cgi_dir,self.timeout=site,php_cgi,cgi_dir,timeout
        self.authority=authority

    def dispatch(self,req,body:bytes)->Response:
        if req.path.endswith(".php") and self.php_cgi is not None:
            return self._run(req,body,php=True)
        if self.cgi_dir and req.path.startswith(self.cgi_dir.rstrip("/")+"/"):
            return self._run(req,body,php=False)
        if req.method not in ("GET","HEAD"):
            return response(405,b"Method Not Allowed",extra={"allow":"GET, HEAD"})
        return self.site.read(req.path,req.method,req.fields)

    def _run(self,req,body:bytes,*,php:bool)->Response:
        try:
            script,name=self.site.resolve_for_handler(req.path)
            mode=os.stat(script,follow_symlinks=False)
            if not stat.S_ISREG(mode.st_mode):
                return response(403,b"Forbidden")
            if php:
                command=[str(self.php_cgi)]
            else:
                if not os.access(script,os.X_OK):
                    return response(403,b"CGI script is not executable")
                command=[script]
            host,port=self.authority.rsplit(":",1)
            env={
                "PATH":"/usr/bin:/bin", "LANG":"C.UTF-8",
                "GATEWAY_INTERFACE":"CGI/1.1", "SERVER_SOFTWARE":"QuantumContentServer/0.1",
                "SERVER_PROTOCOL":"HTTP/1.1", "REQUEST_METHOD":req.method,
                "QUERY_STRING":req.query,"DOCUMENT_ROOT":str(self.site.root),
                "SCRIPT_FILENAME":script,"SCRIPT_NAME":name,
                "REQUEST_URI":name+("?" + req.query if req.query else ""),
                "CONTENT_LENGTH":str(len(body)),"SERVER_NAME":host,
                "SERVER_PORT":port,"HTTP_HOST":self.authority,"HTTPS":"on","REDIRECT_STATUS":"200",
            }
            for key,value in req.fields:
                if key=="content-type":
                    env["CONTENT_TYPE"]=value
                elif key in ("accept","accept-language","cookie","user-agent","authorization"):
                    env["HTTP_"+key.upper().replace("-","_")]=value
            output=self._process(command,env,body)
            return self._parse_output(output,req.method)
        except (OSError,ValueError,TimeoutError,ProtocolError,subprocess.SubprocessError):
            return response(502,b"CGI handler failure")

    def _process(self,command,env,body:bytes)->bytes:
        """Nonblocking bounded pipe exchange, with an absolute process deadline."""
        import resource
        def restrict():
            resource.setrlimit(resource.RLIMIT_CPU,(max(1,int(self.timeout)+1),max(1,int(self.timeout)+1)))
            resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,512*1024*1024))
            resource.setrlimit(resource.RLIMIT_CORE,(0,0))
            resource.setrlimit(resource.RLIMIT_NOFILE,(64,64))
        proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,cwd=self.site.root,
                              env=env,close_fds=True,start_new_session=True,preexec_fn=restrict)
        output=bytearray()
        write_at=0
        with selectors.DefaultSelector() as poll:
            os.set_blocking(proc.stdout.fileno(),False)
            os.set_blocking(proc.stdin.fileno(),False)
            poll.register(proc.stdout,selectors.EVENT_READ)
            if body: poll.register(proc.stdin,selectors.EVENT_WRITE)
            else: proc.stdin.close()
            deadline=time.monotonic()+self.timeout
            try:
                while poll.get_map():
                    remaining=deadline-time.monotonic()
                    if remaining<=0: raise TimeoutError("CGI timeout")
                    for key,_ in poll.select(min(remaining,0.05)):
                        if key.fileobj is proc.stdout:
                            chunk=os.read(proc.stdout.fileno(),65536)
                            if not chunk:
                                poll.unregister(proc.stdout)
                            else:
                                output+=chunk
                                if len(output)>self.site.max_bytes+MAX_CGI_HEADER:
                                    raise ValueError("CGI output exceeds QLH1 body bound")
                        else:
                            try: n=os.write(proc.stdin.fileno(),body[write_at:write_at+65536])
                            except BrokenPipeError: n=0
                            write_at+=n
                            if n==0 or write_at>=len(body):
                                poll.unregister(proc.stdin);proc.stdin.close()
                if proc.wait(timeout=max(0.001,deadline-time.monotonic())):
                    raise ValueError("CGI returned failure")
                return bytes(output)
            except BaseException:
                try: os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                proc.wait()
                raise
            finally:
                for f in (proc.stdin,proc.stdout):
                    if f and not f.closed: f.close()

    def _parse_output(self,data:bytes,method:str)->Response:
        sep=b"\r\n\r\n" if b"\r\n\r\n" in data[:MAX_CGI_HEADER] else b"\n\n"
        if sep not in data[:MAX_CGI_HEADER]:
            raise ProtocolError("CGI response missing headers")
        head,body=data.split(sep,1)
        if len(body)>self.site.max_bytes: raise ProtocolError("CGI body too large")
        status=200
        headers=[]
        for raw in head.replace(b"\r\n",b"\n").split(b"\n"):
            if not raw:continue
            if b":" not in raw:raise ProtocolError("invalid CGI response header")
            name,value=raw.split(b":",1)
            try: name=name.decode("ascii").lower();value=value.strip().decode("ascii")
            except UnicodeError as e:raise ProtocolError("non-ascii CGI header") from e
            if name=="status":
                match=re.match(r"^([2-5][0-9][0-9])(?: .*)?$",value)
                if not match:raise ProtocolError("invalid CGI status")
                status=int(match.group(1))
            elif name not in ("content-length","transfer-encoding","connection","server"):
                headers.append((name,value))
        if not any(n=="content-type" for n,_ in headers):
            headers.append(("content-type","text/html; charset=utf-8"))
        if method=="HEAD" or status in (204,205,304):
            body=b""
        if body: headers.append(("content-length",str(len(body))))
        headers=tuple(sorted(headers))
        fields_encode(headers,response=True)
        return Response(status,headers,body)
