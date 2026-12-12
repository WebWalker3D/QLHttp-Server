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

"""Strict, explicit pinned-peer QCS TOML configuration."""
from dataclasses import dataclass, replace
from pathlib import Path
import ipaddress
import math
import os
import re
import stat
import tomllib

from .protocol import Profile


@dataclass(frozen=True)
class Config:
    root: Path
    identity: Path
    peer: Path
    bind: str
    port: int
    profile: Profile
    index: tuple[str, ...]
    php_cgi: Path | None
    cgi_dir: str | None
    timeout: float
    crypto_suite: int = 2
    php_ini: Path | None = None
    php_front_controller: str | None = None
    node: Path | None = None
    node_app: Path | None = None
    node_route: str = "/"
    handler_timeout: float = 5.0
    virtual_hosts: tuple["Config", ...] = ()


def _text(value, name):
    if not isinstance(value, str) or not value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f"{name} must be a nonempty string without control characters")
    return value


def _integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def _seconds(value, name, low=0.001):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= 300:
        raise ValueError(f"{name} must be between {low} and 300 seconds")
    return float(value)


def _route(value, name, *, allow_root=False):
    value = _text(value, name)
    if value == "/" and allow_root:
        return value
    parts = value[1:].split("/")
    if (not value.startswith("/") or any(not p or p.startswith(".") for p in parts)
            or not re.fullmatch(r"/[A-Za-z0-9_~./-]+", value)):
        raise ValueError(f"{name} must be a canonical route without a trailing slash")
    return value


def load(path) -> Config:
    cfg_path = Path(path).resolve(strict=True)
    fd = os.open(cfg_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("configuration must be a regular file")
        limit = 128 * 1024
        if info.st_size > limit:
            raise ValueError("configuration exceeds size limit")
        raw = source.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("configuration exceeds size limit")
        doc = tomllib.loads(raw.decode("utf-8"))
    if set(doc) - {"server", "handlers", "virtual_hosts"}:
        raise ValueError("unknown QCS configuration section")
    server = doc.get("server", {})
    primary = _site_config(server, doc.get("handlers", {}), cfg_path.parent)
    entries = doc.get("virtual_hosts", [])
    if not isinstance(entries, list) or len(entries) > 63:
        raise ValueError("virtual_hosts must be an array of up to 63 site tables")
    transport_keys = {"identity", "peer", "bind", "port", "timeout_seconds", "crypto_suite"}
    shared = {key: server[key] for key in transport_keys.intersection(server)}
    sites = [primary]
    for entry in entries:
        if not isinstance(entry, dict) or transport_keys.intersection(entry):
            raise ValueError("virtual hosts must be site tables using the shared listener settings")
        settings = {key: value for key, value in entry.items() if key != "handlers"}
        sites.append(_site_config(shared | settings, entry.get("handlers", {}), cfg_path.parent))
    if len(sites) > 1:
        if len({site.profile.authority for site in sites}) != len(sites):
            raise ValueError("duplicate virtual host authority")
        for i, site in enumerate(sites):
            for other in sites[:i]:
                if site.root.is_relative_to(other.root) or other.root.is_relative_to(site.root):
                    raise ValueError("virtual host document roots must be disjoint")
        for site in sites:
            protected = (cfg_path, site.identity, site.peer, site.php_cgi, site.php_ini, site.node, site.node_app)
            if any(path.is_relative_to(other.root) for path in protected if path is not None for other in sites):
                raise ValueError("listener configuration, identities and handler files must be outside all document roots")
    return replace(primary, virtual_hosts=tuple(sites[1:]))


def _site_config(server, handlers, base):
    if not isinstance(server, dict) or not isinstance(handlers, dict):
        raise ValueError("server and handlers sections must be TOML tables")
    required = {"root", "identity", "peer", "authority", "service", "scope_id"}
    allowed = required | {"bind", "port", "index", "max_body_bytes", "timeout_seconds",
                          "max_active_requests", "request_timeout_seconds", "crypto_suite"}
    if set(server) - allowed or required - set(server):
        raise ValueError("invalid or missing server configuration")
    handler_keys = {"php_cgi", "php_ini", "php_front_controller", "cgi_dir", "node",
                    "node_app", "node_route", "timeout_seconds"}
    if set(handlers) - handler_keys:
        raise ValueError("unknown handler setting")

    def locate(value, name):
        candidate = Path(_text(value, name))
        return (candidate if candidate.is_absolute() else base / candidate).resolve(strict=True)

    root = locate(server["root"], "server.root")
    if not root.is_dir():
        raise ValueError("site root must be a directory")
    identity = locate(server["identity"], "server.identity")
    peer = locate(server["peer"], "server.peer")
    if identity.is_relative_to(root) or peer.is_relative_to(root):
        raise ValueError("private identity and peer pins must remain outside the served document root")
    if not identity.is_file() or not peer.is_file():
        raise ValueError("pinned identity files must be regular files")
    bind = _text(server.get("bind", "127.0.0.1"), "server.bind")
    ipaddress.ip_address(bind)
    port = _integer(server.get("port", 49444), "server.port", 1, 65535)
    scope = _text(server["scope_id"], "server.scope_id")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", scope):
        raise ValueError("scope_id must contain exactly 64 hexadecimal characters")
    max_bytes = _integer(server.get("max_body_bytes", 8_388_608), "max_body_bytes", 1, 16_777_216)
    max_active = _integer(server.get("max_active_requests", 4), "max_active_requests", 1, 16)
    request_timeout = _seconds(server.get("request_timeout_seconds", 30), "request_timeout_seconds")
    profile = Profile(_text(server["authority"], "server.authority"),
                      _text(server["service"], "server.service"), bytes.fromhex(scope),
                      max_body=max_bytes, max_active=max_active, deadline_ms=int(request_timeout * 1000))
    index = server.get("index", ["index.html", "index.htm", "index.php"])
    if (not isinstance(index, list) or not index or len(index) > 32
            or any(not isinstance(item, str) or not item or item.startswith(".")
                   or any(c in item for c in ("/", "\\"))
                   or any(ord(c) < 32 or ord(c) == 127 for c in item) for item in index)
            or len(set(index)) != len(index)):
        raise ValueError("invalid index list")

    def external_file(key, *, executable=False):
        if key not in handlers:
            return None
        candidate = locate(handlers[key], f"handlers.{key}")
        if candidate.is_relative_to(root):
            raise ValueError(f"{key} must remain outside the served document root")
        if not candidate.is_file() or executable and not os.access(candidate, os.X_OK):
            raise ValueError(f"{key} must be a regular {'executable' if executable else 'file'}")
        return candidate

    php_cgi = external_file("php_cgi", executable=True)
    php_ini = external_file("php_ini")
    php_front_controller = handlers.get("php_front_controller")
    if php_ini is not None or php_front_controller is not None:
        if php_cgi is None:
            raise ValueError("PHP settings require php_cgi")
    if php_front_controller is not None:
        php_front_controller = _route(php_front_controller, "php_front_controller")
        if not php_front_controller.endswith(".php"):
            raise ValueError("php_front_controller must name a .php script")
    cgi_dir = _route(handlers["cgi_dir"], "cgi_dir") if "cgi_dir" in handlers else None
    node = external_file("node", executable=True)
    node_app = external_file("node_app")
    if (node is None) != (node_app is None) or "node_route" in handlers and node is None:
        raise ValueError("Node requires both node and node_app")
    node_route = _route(handlers.get("node_route", "/"), "node_route", allow_root=True)
    if node_app is not None and node_app.suffix not in {".mjs", ".js", ".cjs"}:
        raise ValueError("node_app must be a JavaScript module")
    timeout = _seconds(server.get("timeout_seconds", 30), "timeout_seconds", low=1)
    handler_timeout = _seconds(handlers.get("timeout_seconds", 5), "handlers.timeout_seconds")
    crypto_suite = _integer(server.get("crypto_suite", 2), "crypto_suite", 1, 2)
    return Config(root, identity, peer, bind, port, profile, tuple(index), php_cgi, cgi_dir,
                  timeout, crypto_suite, php_ini, php_front_controller, node, node_app,
                  node_route, handler_timeout)
