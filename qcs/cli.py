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

"""Quantum Content Server CLI with explicit peer trust and local diagnostics."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import sys
import time

from . import __version__
from . import protocol as p
from .config import load
from .protocol import ProtocolError
from .site import Site
from .handlers import Handlers
from .server import serve_connection
from .client import fetch


def _transport(cfg):
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey, MLDSA65PublicKey
    from quantum_leap.files import read_pin, read_regular
    from quantum_leap import session
    identity = MLDSA65PrivateKey.from_seed_bytes(read_regular(str(cfg.identity), 32, secret=True))
    peer = MLDSA65PublicKey.from_public_bytes(read_pin(str(cfg.peer)))
    if identity.public_key().public_bytes_raw() == peer.public_bytes_raw():
        raise ValueError("server and client must use distinct identities")
    return session, identity, peer


def _handlers(cfg):
    return Handlers(Site(cfg.root, cfg.index, cfg.profile.max_body), php_cgi=cfg.php_cgi,
                    php_ini=cfg.php_ini, php_front_controller=cfg.php_front_controller,
                    cgi_dir=cfg.cgi_dir, node=cfg.node, node_app=cfg.node_app,
                    node_route=cfg.node_route, timeout=cfg.handler_timeout,
                    authority=cfg.profile.authority)


def _serve(session, sock, key, peer, cfg, handlers, *, max_requests):
    """A bad authenticated association must not terminate the listening socket."""
    virtual_hosts = {host.profile.authority.encode("ascii"): (host.profile, _handlers(host))
                     for host in cfg.virtual_hosts}
    while True:
        try:
            with session.accept(sock, key, peer, cfg.timeout, suite=cfg.crypto_suite) as conn:
                count = serve_connection(conn, cfg.profile, handlers,
                                         idle_seconds=cfg.timeout, max_requests=max_requests,
                                         virtual_hosts=virtual_hosts)
                print(json.dumps({"event": "session-complete", "requests": count}),
                      file=sys.stderr, flush=True)
        except TimeoutError:
            continue
        except KeyboardInterrupt:
            return
        except (ValueError, RuntimeError, ConnectionError) as error:
            print(json.dumps({"event": "session-rejected", "error": str(error)}),
                  file=sys.stderr, flush=True)


def _bundled_runtimes():
    from .bundle import bundle_root
    root = bundle_root()
    if root is None:
        return None, None, None
    php = root / "runtimes/php/bin/php-cgi"
    ini = root / "runtimes/php/php.ini"
    node = root / "runtimes/node/bin/node"
    return (php if php.is_file() else None, ini if ini.is_file() else None,
            node if node.is_file() else None)


def _initialize(directory, authority, port):
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
    from quantum_leap.files import write_new
    scope = secrets.token_bytes(32)
    p.Profile(authority, "qcs/site/v1", scope)
    if not 1 <= port <= 65535:
        raise ValueError("port must be between 1 and 65535")
    destination = Path(directory).absolute()
    if destination.exists():
        raise ValueError(f"destination already exists: {destination}")
    keys = {role: MLDSA65PrivateKey.generate() for role in ("server", "client")}
    php, ini, node = _bundled_runtimes()
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        (destination / "identities").mkdir(mode=0o700)
        (destination / "site").mkdir()
        (destination / "site/index.html").write_text(
            "<!doctype html><meta charset=utf-8><title>Quantum Content Server</title>"
            "<h1>Quantum Content Server is serving over QLHttp.</h1>\n", encoding="utf-8")
        for role, key in keys.items():
            write_new(str(destination / f"identities/{role}.key"), key.private_bytes_raw())
            write_new(str(destination / f"identities/{role}.pub"), key.public_key().public_bytes_raw(), 0o644)
        for role, peer in (("server", "client"), ("client", "server")):
            content = (
                '[server]\nroot = "site"\n'
                f'identity = "identities/{role}.key"\npeer = "identities/{peer}.pub"\n'
                f'bind = "127.0.0.1"\nport = {port}\nauthority = {json.dumps(authority)}\n'
                f'service = "qcs/site/v1"\nscope_id = "{scope.hex()}"\n'
                'crypto_suite = 2\nindex = ["index.html", "index.htm", "index.php"]\n'
                'max_body_bytes = 8388608\nmax_active_requests = 4\n'
                'request_timeout_seconds = 30\ntimeout_seconds = 30\n'
            )
            if role == "server" and php:
                content += '\n[handlers]\n' + f'php_cgi = {json.dumps(str(php), ensure_ascii=False)}\n'
                if ini:
                    content += f'php_ini = {json.dumps(str(ini), ensure_ascii=False)}\n'
            (destination / f"{role}.toml").write_text(content, encoding="utf-8")
    except BaseException:
        shutil.rmtree(destination)
        raise
    return {"created": str(destination), "server_config": str(destination / "server.toml"),
            "client_config": str(destination / "client.toml"), "crypto_suite": 2,
            "bundled_php": php is not None, "bundled_node_available": node is not None}


def _positive(value):
    number = int(value)
    if not 1 <= number <= 127:
        raise argparse.ArgumentTypeError("must be between 1 and 127")
    return number


def _fetch_input(args, cfg):
    if args.head and args.method not in (None, "HEAD"):
        raise ValueError("--head conflicts with --method")
    method = "HEAD" if args.head else args.method or ("POST" if args.data is not None or args.data_file else "GET")
    if args.data is not None:
        body = args.data.encode("utf-8")
    elif args.data_file:
        from quantum_leap.files import read_regular
        body = (sys.stdin.buffer.read(cfg.profile.max_body + 1) if args.data_file == "-"
                else read_regular(args.data_file, cfg.profile.max_body))
    else:
        body = b""
    if len(body) > cfg.profile.max_body:
        raise ValueError("request body exceeds configured limit")
    fields = []
    for header in args.header:
        name, separator, value = header.partition(":")
        if not separator:
            raise ValueError("headers must use NAME: VALUE syntax")
        fields.append((name.lower(), value.strip(" \t")))
    fields = tuple(sorted(fields, key=lambda item: item[0]))
    raw = p.request_head(method, args.path, body, fields, deadline_ms=cfg.profile.deadline_ms)
    p.parse_request(p.Framer().feed(raw)[0], cfg.profile)
    return method, body, fields


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qcs", description="Quantum Content Server — QLH1 over pinned QLS6")
    parser.add_argument("--version", action="version", version="Quantum Content Server " + __version__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a local site and two distinct pinned development identities")
    init.add_argument("--directory", default="qcs-site")
    init.add_argument("--authority", default="demo.ql:443")
    init.add_argument("--port", type=int, default=49444)
    check = commands.add_parser("check", help="validate configuration, private-key permissions and peer pins")
    serve = commands.add_parser("serve", help="serve authenticated QLS6 associations from one configured peer")
    client = commands.add_parser("fetch", help="fetch or submit a verified QLHttp resource")
    verify = commands.add_parser("verify-bundle", help="verify every packaged file against manifest.json")
    verify.add_argument("--directory")
    diagnostic = commands.add_parser("self-test", help="exercise encrypted loopback and configured bundled runtimes")
    diagnostic.add_argument("--php-cgi", type=Path)
    diagnostic.add_argument("--php-ini", type=Path)
    diagnostic.add_argument("--node", type=Path)
    for command in (check, serve, client):
        command.add_argument("--config", required=True)
    serve.add_argument("--max-requests", type=_positive, default=100)
    client.add_argument("--host", required=True)
    client.add_argument("--path", default="/")
    client.add_argument("--head", action="store_true")
    client.add_argument("--method", choices=("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"))
    client.add_argument("--header", "-H", action="append", default=[])
    payload = client.add_mutually_exclusive_group()
    payload.add_argument("--data", help="UTF-8 request body; defaults method to POST")
    payload.add_argument("--data-file", help="bounded request body from a regular file, or '-' for stdin")
    client.add_argument("--output", help="write verified body to a new file (never overwrite)")
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            print(json.dumps(_initialize(args.directory, args.authority, args.port), sort_keys=True))
            return 0
        if args.command == "verify-bundle":
            from .bundle import bundle_root, verify_bundle
            root = Path(args.directory) if args.directory else bundle_root()
            if root is None:
                raise ValueError("supply --directory when running from source")
            manifest = verify_bundle(root)
            print(json.dumps({"valid": True, "directory": str(root), "version": manifest.get("version")}))
            return 0
        if args.command == "self-test":
            from .selftest import run
            php, ini, node = _bundled_runtimes()
            print(json.dumps(run(php_cgi=args.php_cgi or php, php_ini=args.php_ini or ini,
                                 node=args.node or node), sort_keys=True))
            return 0
        cfg = load(args.config)
        if args.command == "fetch":
            method, body, fields = _fetch_input(args, cfg)
        session, key, peer = _transport(cfg)
        if args.command == "check":
            for host in (cfg, *cfg.virtual_hosts):
                _handlers(host)
            print(json.dumps({"valid": True, "root": str(cfg.root), "authority": cfg.profile.authority,
                              "service": cfg.profile.service, "crypto_suite": cfg.crypto_suite,
                              "php_enabled": cfg.php_cgi is not None, "node_enabled": cfg.node is not None,
                              "cgi_enabled": cfg.cgi_dir is not None,
                              "max_body_bytes": cfg.profile.max_body,
                              "max_active_requests": cfg.profile.max_active,
                              **({"virtual_hosts": [
                                  {"authority": host.profile.authority, "root": str(host.root),
                                   "service": host.profile.service} for host in cfg.virtual_hosts
                              ]} if cfg.virtual_hosts else {})}, sort_keys=True))
            return 0
        family = socket.AF_INET6 if ":" in cfg.bind else socket.AF_INET
        with socket.socket(family, socket.SOCK_DGRAM) as sock:
            if family == socket.AF_INET6:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            if args.command == "serve":
                handlers = _handlers(cfg)
                sock.bind((cfg.bind, cfg.port))
                print(json.dumps({"listening": sock.getsockname(), "authority": cfg.profile.authority,
                                  "mode": "pinned-peer-only", "crypto_suite": cfg.crypto_suite,
                                  "version": __version__}), flush=True)
                _serve(session, sock, key, peer, cfg, handlers, max_requests=args.max_requests)
            else:
                addresses = socket.getaddrinfo(args.host, cfg.port, family, socket.SOCK_DGRAM)
                if not addresses:
                    raise ValueError("host does not resolve in the configured bind address family")
                sock.bind((cfg.bind, 0))
                with session.connect(sock, addresses[0][4], key, peer, cfg.timeout, suite=cfg.crypto_suite) as conn:
                    code, headers, data = fetch(conn, cfg.profile, args.path, method=method,
                                                body=body, fields=fields, timeout=cfg.timeout)
                    try:
                        conn.close()
                        deadline = time.monotonic() + min(cfg.timeout, 2)
                        while conn.pending and time.monotonic() < deadline:
                            conn.poll(min(deadline, time.monotonic() + .01))
                    except RuntimeError:
                        pass
                if args.output:
                    from quantum_leap.files import write_new
                    write_new(args.output, data)
                else:
                    sys.stdout.buffer.write(data)
                print(json.dumps({"status": code, "bytes": len(data), "headers": headers}), file=sys.stderr)
                return 0 if code < 400 else 1
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print("qcs: " + str(error), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
