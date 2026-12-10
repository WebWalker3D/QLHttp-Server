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

"""Operator diagnostic: real encrypted loopback with optional packaged runtimes."""
from pathlib import Path
import socket
import tempfile
import threading
import time

from . import __version__
from . import protocol as p
from .client import Client
from .handlers import Handlers
from .server import serve_connection
from .site import Site


def run(*, php_cgi=None, php_ini=None, node=None):
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
    from quantum_leap import session, __version__ as ql_version
    profile = p.Profile("selftest.ql:443", "qcs/selftest/v1", b"\0" * 32)
    server_key, client_key = MLDSA65PrivateKey.generate(), MLDSA65PrivateKey.generate()
    checks = []
    errors, completed = [], []
    count = 4 + (php_cgi is not None) + (node is not None)

    def require(condition, detail):
        if not condition:
            raise RuntimeError("self-test failed: " + detail)

    with tempfile.TemporaryDirectory(prefix="qcs-selftest-") as temporary:
        directory = Path(temporary)
        root = directory / "site"
        root.mkdir()
        (root / "hello.txt").write_bytes(b"0123456789")
        if php_cgi is not None:
            (root / "hello.php").write_text(
                '<?php header("Content-Type: text/plain"); '
                'setcookie("first", "1"); setcookie("second", "2"); '
                'date_default_timezone_set("America/New_York"); '
                'echo "PHP:" . ($_POST["value"] ?? "missing") . ":" . date("P", 0);', encoding="utf-8")
        app = directory / "app.mjs"
        if node is not None:
            app.write_text(
                'export default async request => ({status: 201, headers: '
                '[["content-type","text/plain"],["set-cookie","first=1"],'
                '["set-cookie","second=2"]], body: request.method + ":" + request.body.toString()});',
                encoding="utf-8")
        handlers = Handlers(Site(root), php_cgi=php_cgi, php_ini=php_ini,
                            node=node, node_app=app if node is not None else None,
                            node_route="/api", authority=profile.authority)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            address = listener.getsockname()

            def receive():
                try:
                    with session.accept(listener, server_key, client_key.public_key(), 10, suite=2) as connection:
                        completed.append(serve_connection(connection, profile, handlers,
                                                          idle_seconds=10, max_requests=count))
                except BaseException as error:
                    errors.append(error)

            worker = threading.Thread(target=receive, daemon=True)
            worker.start()
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.bind(("127.0.0.1", 0))
                    with session.connect(sock, address, client_key, server_key.public_key(), 10, suite=2) as connection:
                        client = Client(connection, profile)
                        status, fields, body = client.request("/hello.txt", timeout=10)
                        require(status == 200 and body == b"0123456789", "static body")
                        tag = dict(fields)["etag"]
                        checks.append("static")
                        status, fields, body = client.request("/hello.txt", method="HEAD", timeout=10)
                        require(status == 200 and not body and dict(fields).get("content-length") == "10", "HEAD metadata")
                        checks.append("head")
                        status, fields, body = client.request("/hello.txt", fields=(("range", "bytes=2-4"),), timeout=10)
                        require(status == 206 and body == b"234" and dict(fields).get("content-range") == "bytes 2-4/10", "byte range")
                        checks.append("range")
                        status, fields, body = client.request("/hello.txt", fields=(("if-none-match", tag),), timeout=10)
                        require(status == 304 and not body, "conditional cache")
                        checks.append("conditional")
                        if php_cgi is not None:
                            status, fields, body = client.request("/hello.php", method="POST", body=b"value=qcs",
                                fields=(("content-type", "application/x-www-form-urlencoded"),), timeout=10)
                            require(status == 200 and body == b"PHP:qcs:-05:00",
                                    f"PHP form/timezone execution (status={status}, body={body[:256]!r})")
                            require(len([value for name, value in fields if name == "set-cookie"]) == 2, "PHP repeated cookies")
                            checks.append("php")
                        if node is not None:
                            status, fields, body = client.request("/api/echo", method="POST", body=b"qcs", timeout=10)
                            require(status == 201 and body == b"POST:qcs",
                                    f"Node application execution (status={status}, body={body[:256]!r})")
                            require([value for name, value in fields if name == "set-cookie"] == ["first=1", "second=2"], "Node cookie order")
                            checks.append("node")
                        deadline = time.monotonic() + 2
                        while connection.pending and time.monotonic() < deadline:
                            connection.poll(min(deadline, time.monotonic() + .01))
            finally:
                worker.join(12)
            require(not worker.is_alive(), "server termination")
            if errors:
                raise RuntimeError("self-test server failure: " + str(errors[0])) from errors[0]
            require(completed == [count], "completed exchange count")
    return {"ok": True, "version": __version__, "quantum_leap": ql_version,
            "crypto_suite": 2, "checks": checks}
