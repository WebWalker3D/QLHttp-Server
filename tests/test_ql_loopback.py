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

from dataclasses import replace
import socket
import tempfile
import threading
from pathlib import Path
import unittest
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from quantum_leap import session
from qcs import protocol as p
from qcs.site import Site
from qcs.handlers import Handlers
from qcs.server import serve_connection
from qcs.client import fetch

class LiveQLHttpTests(unittest.TestCase):
    def test_pinned_qls6_static_roundtrip(self):
        server_key=MLDSA65PrivateKey.generate()
        client_key=MLDSA65PrivateKey.generate()
        profile=p.Profile("example.ql:443","example/site/v1",b"\0"*32)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"index.html").write_bytes(b"<h1>QLHttp live</h1>")
            failures=[];counts=[]
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as server_sock:
                server_sock.bind(("127.0.0.1",0))
                address=server_sock.getsockname()
                def run():
                    try:
                        with session.accept(server_sock,server_key,client_key.public_key(),10) as conn:
                            counts.append(serve_connection(conn,profile,Handlers(Site(root)),idle_seconds=10,max_requests=1))
                    except BaseException as e: failures.append(e)
                t=threading.Thread(target=run,daemon=True)
                t.start()
                try:
                    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                        sock.bind(("127.0.0.1",0))
                        with session.connect(sock,address,client_key,server_key.public_key(),10) as conn:
                            status,fields,data=fetch(conn,profile,"/",timeout=12)
                            self.assertEqual(status,200)
                            self.assertEqual(data,b"<h1>QLHttp live</h1>")
                            self.assertIn("etag",dict(fields))
                finally:t.join(15)
                self.assertFalse(t.is_alive(),"QLHttp server did not exit")
                if failures:raise failures[0]
                self.assertEqual(counts,[1])

    def test_virtual_hosts_share_listener_and_bind_each_association(self):
        server_key = MLDSA65PrivateKey.generate()
        client_key = MLDSA65PrivateKey.generate()
        first = p.Profile("first.ql:443", "example/first", bytes(32))
        second = p.Profile("second.ql:443", "example/second", b"x" * 32, max_body=4096)
        unknown = replace(second, authority="unknown.ql:443")
        wrong_scope = replace(second, scope_id=bytes(32))
        wrong_service = replace(second, service="example/first")
        outcomes = []
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            root = Path(tmp)
            handlers = []
            for name in ("first", "second"):
                site = root / name
                site.mkdir()
                (site / "index.html").write_text(name)
                handlers.append(Handlers(Site(site)))
            listener.bind(("127.0.0.1", 0))

            def run():
                for _ in range(5):
                    try:
                        with session.accept(listener, server_key, client_key.public_key(), 5) as conn:
                            outcomes.append(serve_connection(
                                conn, first, handlers[0], idle_seconds=5, max_requests=1,
                                virtual_hosts={second.authority.encode(): (second, handlers[1])},
                            ))
                    except Exception as error:
                        outcomes.append(error)

            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            for profile, content in ((second, b"second"), (unknown, None), (wrong_scope, None),
                                     (wrong_service, None), (first, b"first")):
                with self.subTest(authority=profile.authority, service=profile.service, content=content):
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                        sock.bind(("127.0.0.1", 0))
                        with session.connect(sock, listener.getsockname(), client_key, server_key.public_key(), 5) as conn:
                            if content is None:
                                with self.assertRaises((TimeoutError, ConnectionError, p.ProtocolError)):
                                    fetch(conn, profile, "/", timeout=1)
                            else:
                                status, _, body = fetch(conn, profile, "/", timeout=5)
                                self.assertEqual((status, body), (200, content))
            worker.join(6)
            self.assertFalse(worker.is_alive())
        self.assertEqual(outcomes[::4], [1, 1])
        self.assertRegex(str(outcomes[1]), "unknown virtual host")
        for error in outcomes[2:4]:
            self.assertIsInstance(error, p.ProtocolError)
            self.assertRegex(str(error), "hello service, authority or limits mismatch")

    def test_large_asset_streams_across_many_ql_records(self):
        body=b"QL-CONTENT-"*16384
        client_key=MLDSA65PrivateKey.generate()
        server_key=MLDSA65PrivateKey.generate()
        profile=p.Profile("example.ql:443","example/site/v1",b"\0"*32)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp)/"asset.bin").write_bytes(body)
            errors=[]
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as srv:
                srv.bind(("127.0.0.1",0))
                def receiver():
                    try:
                        with session.accept(srv,server_key,client_key.public_key(),10) as conn:
                            serve_connection(conn,profile,Handlers(Site(tmp)),idle_seconds=12,max_requests=1)
                    except BaseException as error:errors.append(error)
                worker=threading.Thread(target=receiver,daemon=True)
                worker.start()
                try:
                    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                        sock.bind(("127.0.0.1",0))
                        with session.connect(sock,srv.getsockname(),client_key,server_key.public_key(),10) as conn:
                            code,fields,received=fetch(conn,profile,"/asset.bin",timeout=15)
                            self.assertEqual(code,200)
                            self.assertEqual(received,body)
                finally:worker.join(18)
                self.assertFalse(worker.is_alive(),"large response did not finish")
                if errors:raise errors[0]


class ReusableClientTests(unittest.TestCase):
    def test_hybrid_session_reuses_connection_for_upload_and_head(self):
        from qcs import client as qclient
        from qcs.site import Response,response
        self.assertTrue(hasattr(qclient,"Client"),"a reusable request client is required")
        server_key=MLDSA65PrivateKey.generate()
        client_key=MLDSA65PrivateKey.generate()
        profile=p.Profile("example.ql:443","example/site/v1",bytes(32))
        body=b"upload-content-"*12000
        calls=[]
        class App:
            def dispatch(self,req,data):
                calls.append((req.method,req.query,len(data)))
                if req.method=="HEAD":return Response(200,(("content-length","987"),),b"")
                if req.method=="POST":return Response(201,(("set-cookie","a=z"),("set-cookie","a=a")),data)
                return response(200,b"hello")
        failures=[];counts=[]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as srv:
            srv.bind(("127.0.0.1",0))
            def serve():
                try:
                    with session.accept(srv,server_key,client_key.public_key(),10,suite=2) as conn:
                        counts.append(serve_connection(conn,profile,App(),idle_seconds=10,max_requests=3))
                except BaseException as error:failures.append(error)
            worker=threading.Thread(target=serve,daemon=True)
            worker.start()
            try:
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                    sock.bind(("127.0.0.1",0))
                    with session.connect(sock,srv.getsockname(),client_key,server_key.public_key(),10,suite=2) as conn:
                        self.assertEqual(conn.suite,2)
                        client=qclient.Client(conn,profile)
                        self.assertEqual(client.request("/",timeout=10)[2],b"hello")
                        status,fields,data=client.request("/",method="HEAD",timeout=10)
                        self.assertEqual((status,dict(fields)["content-length"],data),(200,"987",b""))
                        status,fields,data=client.request("/submit?a=1&a=2",method="POST",body=body,fields=(("content-type","application/octet-stream"),),timeout=15)
                        self.assertEqual((status,fields,data),(201,(("set-cookie","a=z"),("set-cookie","a=a")),body))
                        self.assertTrue(client.draining)
                        with self.assertRaises(p.ProtocolError):client.request("/")
            finally:worker.join(15)
            self.assertFalse(worker.is_alive())
            if failures:raise failures[0]
        self.assertEqual(counts,[3])
        self.assertEqual(calls,[("GET","",0),("HEAD","",0),("POST","a=1&a=2",len(body))])
