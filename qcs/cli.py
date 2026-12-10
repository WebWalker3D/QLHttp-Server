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

"""Quantum Content Server CLI: explicit QL peer trust, no HTTP socket."""
import argparse
import json
import socket
import sys
import time
from pathlib import Path
from . import __version__
from .config import load
from .protocol import ProtocolError
from .site import Site
from .handlers import Handlers
from .server import serve_connection
from .client import fetch

def _transport(cfg):
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey,MLDSA65PublicKey
    from quantum_leap.files import read_pin,read_regular
    from quantum_leap import session
    identity=MLDSA65PrivateKey.from_seed_bytes(read_regular(str(cfg.identity),32,secret=True))
    peer=MLDSA65PublicKey.from_public_bytes(read_pin(str(cfg.peer)))
    return session,identity,peer

def main(argv=None):
    parser=argparse.ArgumentParser(prog="qcs",description="Quantum Content Server — QLH1 over pinned QLS6")
    parser.add_argument("--version",action="version",version="Quantum Content Server "+__version__)
    commands=parser.add_subparsers(dest="command",required=True)
    check=commands.add_parser("check",help="validate configuration and site path")
    serve=commands.add_parser("serve",help="serve one pinned QL client per authenticated QLS6 association")
    client=commands.add_parser("fetch",help="fetch a QLHttp resource from a pinned server")
    for command in (check,serve,client):
        command.add_argument("--config",required=True)
    serve.add_argument("--max-requests",type=int,default=100)
    client.add_argument("--host",required=True)
    client.add_argument("--path",default="/")
    client.add_argument("--head",action="store_true")
    args=parser.parse_args(argv)
    try:
        cfg=load(args.config)
        if args.command=="check":
            print(json.dumps({"valid":True,"root":str(cfg.root),"authority":cfg.profile.authority,
                              "service":cfg.profile.service,"php_enabled":cfg.php_cgi is not None,
                              "cgi_enabled":cfg.cgi_dir is not None},sort_keys=True))
            return 0
        session,key,peer=_transport(cfg)
        family=socket.AF_INET6 if ":" in cfg.bind else socket.AF_INET
        with socket.socket(family,socket.SOCK_DGRAM) as sock:
            if family==socket.AF_INET6:sock.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,1)
            if args.command=="serve":
                site=Site(cfg.root,cfg.index,cfg.profile.max_body)
                handlers=Handlers(site,php_cgi=cfg.php_cgi,cgi_dir=cfg.cgi_dir,authority=cfg.profile.authority)
                sock.bind((cfg.bind,cfg.port))
                print(json.dumps({"listening":sock.getsockname(),"authority":cfg.profile.authority,
                                  "mode":"pinned-peer-only","version":__version__}),flush=True)
                while True:
                    try:
                        with session.accept(sock,key,peer,30) as conn:
                            serve_connection(conn,cfg.profile,handlers,idle_seconds=cfg.timeout,
                                             max_requests=args.max_requests)
                    except TimeoutError:continue
                    except KeyboardInterrupt:break
            else:
                sock.bind((cfg.bind,0))
                with session.connect(sock,(args.host,cfg.port),key,peer,30) as conn:
                    code,headers,data=fetch(conn,cfg.profile,args.path,
                                            method="HEAD" if args.head else "GET",timeout=cfg.timeout)
                    try:conn.close()
                    except RuntimeError:pass
                sys.stdout.buffer.write(data)
                print(json.dumps({"status":code,"bytes":len(data),"headers":dict(headers)}),file=sys.stderr)
                return 0 if code<400 else 1
    except (OSError,ValueError,ProtocolError,ImportError) as error:
        print("qcs: "+str(error),file=sys.stderr)
        return 2
    return 0

if __name__=="__main__":
    raise SystemExit(main())
