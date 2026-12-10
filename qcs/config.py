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

"""Explicit pinned-peer QCS TOML configuration. No automatic trust or discovery."""
from dataclasses import dataclass
from pathlib import Path
import ipaddress
import os
import tomllib
from .protocol import Profile

@dataclass(frozen=True)
class Config:
    root:Path
    identity:Path
    peer:Path
    bind:str
    port:int
    profile:Profile
    index:tuple[str,...]
    php_cgi:Path|None
    cgi_dir:str|None
    timeout:float

def load(path)->Config:
    cfg_path=Path(path).resolve(strict=True)
    with cfg_path.open("rb") as f: doc=tomllib.load(f)
    if set(doc)-{"server","handlers"}:
        raise ValueError("unknown QCS configuration section")
    server=doc.get("server",{})
    handlers=doc.get("handlers",{})
    required={"root","identity","peer","authority","service","scope_id"}
    allowed=required|{"bind","port","index","max_body_bytes","timeout_seconds","scope_id"}
    if set(server)-allowed or required-set(server):
        raise ValueError("invalid or missing server configuration")
    if set(handlers)-{"php_cgi","cgi_dir"}:
        raise ValueError("unknown handler setting")
    base=cfg_path.parent
    def locate(value):
        p=Path(value)
        return (p if p.is_absolute() else base/p).resolve(strict=True)
    root=locate(server["root"])
    if not root.is_dir():raise ValueError("site root must be a directory")
    identity,peer=locate(server["identity"]),locate(server["peer"])
    if identity.is_relative_to(root) or peer.is_relative_to(root):
        raise ValueError("private identity and peer pins must remain outside the served document root")
    if not identity.is_file() or not peer.is_file():
        raise ValueError("pinned identity files missing")
    bind=server.get("bind","127.0.0.1")
    ipaddress.ip_address(bind)
    port=server.get("port",49444)
    if type(port)!=int or not 1<=port<=65535:raise ValueError("invalid UDP port")
    max_bytes=server.get("max_body_bytes",8_388_608)
    profile=Profile(server["authority"],server["service"],
                    bytes.fromhex(server["scope_id"]),max_body=max_bytes)
    index=tuple(server.get("index",["index.html","index.htm"]))
    if not index or any(not isinstance(x,str) or "/" in x or "\\" in x or x.startswith(".") for x in index):
        raise ValueError("invalid index list")
    php_cgi=locate(handlers["php_cgi"]) if handlers.get("php_cgi") else None
    if php_cgi is not None and php_cgi.is_relative_to(root):
        raise ValueError("PHP runtime must remain outside the served document root")
    if php_cgi is not None and not (php_cgi.is_file() and os.access(php_cgi,os.X_OK)):
        raise ValueError("configured bundled PHP-CGI is not executable")
    cgi_dir=handlers.get("cgi_dir")
    if cgi_dir is not None and (not cgi_dir.startswith("/") or ".." in cgi_dir.split("/") or cgi_dir=="/"):
        raise ValueError("invalid CGI route prefix")
    timeout=server.get("timeout_seconds",30)
    if type(timeout) not in (int,float) or not 1<=timeout<=300:
        raise ValueError("invalid session timeout")
    return Config(root,identity,peer,bind,port,profile,index,php_cgi,cgi_dir,float(timeout))
