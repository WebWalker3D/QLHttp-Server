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

"""Explicit CGI, PHP-CGI and per-request Node application workers.

Workers run under the server's OS identity. Descriptor-safe script selection,
resource limits, deadlines and bounded pipes are not an application sandbox.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import time
from urllib.parse import quote

from . import __version__
from .site import Response, response
from .protocol import fields_encode, ProtocolError

MAX_CGI_HEADER = 16384
TIMEOUT = 5.0
_CGI_MEMORY = 512 * 1024 * 1024
_HOP_FIELDS = frozenset({
    "connection", "proxy-connection", "keep-alive", "upgrade", "te", "trailer",
})


def _request_target(req):
    target = getattr(req, "target", "")
    if target:
        return target
    path = quote(req.path, safe="/!$&'()*+,;=:@-._~")
    return path + ("?" + req.query if req.query else "")


def _route_matches(path, prefix):
    return prefix == "/" or path == prefix or path.startswith(prefix.rstrip("/") + "/")


class Handlers:
    def __init__(self, site, *, php_cgi: Path | None = None,
                 php_ini: Path | None = None, php_front_controller: str | None = None,
                 cgi_dir: str | None = None, node: Path | None = None,
                 node_app: Path | None = None, node_route: str = "/",
                 timeout=TIMEOUT, authority="localhost:443"):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("invalid handler timeout")
        if (node is None) != (node_app is None):
            raise ValueError("node and node_app must be configured together")
        if php_front_controller is not None and php_cgi is None:
            raise ValueError("PHP front controller requires PHP-CGI")
        self.site = site
        self.php_cgi = php_cgi
        self.php_ini = php_ini
        self.php_front_controller = php_front_controller
        self.cgi_dir = cgi_dir
        self.node = node
        self.node_app = node_app
        self.node_route = node_route.rstrip("/") or "/"
        self.timeout = float(timeout)
        self.authority = authority

    def dispatch(self, req, body: bytes) -> Response:
        result = self._dispatch(req, body)
        return result.with_head() if req.method == "HEAD" else result

    def _dispatch(self, req, body):
        if len(body) > self.site.max_bytes:
            return response(413, b"Request exceeds configured body cap")
        # Explicit PHP takes precedence when PHP files live in a CGI directory.
        if self.php_cgi is not None and req.path.lower().endswith(".php"):
            return self._run(req, body, php=True)
        if self.cgi_dir and _route_matches(req.path, self.cgi_dir):
            return self._run(req, body, php=False)

        missing = False
        if self.php_cgi is not None:
            try:
                fd, info, name = self.site.open_for_handler(req.path)
            except (FileNotFoundError, NotADirectoryError):
                missing = True
            except (PermissionError, ValueError, OSError):
                return response(403, b"Forbidden")
            else:
                try:
                    if name.lower().endswith(".php"):
                        if name != req.path and not req.path.endswith("/"):
                            target = _request_target(req).partition("?")[0] + "/"
                            if req.query:
                                target += "?" + req.query
                            return response(308, b"", extra={"location": target})
                        return self._execute_script(req, body, fd, info, name, php=True)
                finally:
                    os.close(fd)

        if self.node is not None and _route_matches(req.path, self.node_route):
            return self._run_node(req, body)
        if missing and self.php_front_controller is not None:
            return self._run(req, body, php=True, path=self.php_front_controller)
        return self.site.read(req.path, req.method, req.fields, query=req.query)

    def _run(self, req, body: bytes, *, php: bool, path=None) -> Response:
        try:
            fd, info, name = self.site.open_for_handler(path or req.path)
        except (FileNotFoundError, NotADirectoryError):
            return response(404, b"Not Found")
        except (PermissionError, ValueError, OSError):
            return response(403, b"Forbidden")
        try:
            return self._execute_script(req, body, fd, info, name, php=php)
        finally:
            os.close(fd)

    def _execute_script(self, req, body, fd, info, name, *, php):
        try:
            if not stat.S_ISREG(info.st_mode):
                return response(403, b"Forbidden")
            # Keep the validated inode open through exec. Never reopen the URL's
            # filesystem pathname after checking it (including PHP index files).
            script = f"/proc/self/fd/{fd}"
            if php:
                command = [str(self.php_cgi)]
                command += ["-c", str(self.php_ini)] if self.php_ini else ["-n"]
            else:
                if not info.st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
                    return response(403, b"CGI script is not executable")
                command = [script]
            host, port = self.authority.rsplit(":", 1)
            env = {
                "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                "GATEWAY_INTERFACE": "CGI/1.1",
                "SERVER_SOFTWARE": "QuantumContentServer/" + __version__,
                "SERVER_PROTOCOL": "HTTP/1.1", "REQUEST_METHOD": req.method,
                "QUERY_STRING": req.query, "DOCUMENT_ROOT": str(self.site.root),
                "SCRIPT_FILENAME": script, "SCRIPT_NAME": name,
                "REQUEST_URI": _request_target(req),
                "CONTENT_LENGTH": str(len(body)), "SERVER_NAME": host,
                "SERVER_PORT": port, "HTTP_HOST": self.authority,
                "HTTPS": "on", "REDIRECT_STATUS": "200",
                "PHP_INI_SCAN_DIR": "",
            }
            for key, value in req.fields:
                if key == "content-type":
                    env["CONTENT_TYPE"] = value
                elif key not in {"content-length", "proxy"} | _HOP_FIELDS:
                    # Only unambiguous CGI variable names; never introduce the
                    # HTTP_PROXY variable interpreted by outbound HTTP tools.
                    if re.fullmatch(r"[a-z0-9-]+", key):
                        env["HTTP_" + key.upper().replace("-", "_")] = value
            output = self._process(command, env, body, pass_fds=(fd,))
            return self._parse_output(output, req.method)
        except (TimeoutError, subprocess.TimeoutExpired):
            return response(504, b"Application handler timed out")
        except (OSError, ValueError, ProtocolError, subprocess.SubprocessError):
            return response(502, b"CGI handler failure")

    def _run_node(self, req, body):
        try:
            request = json.dumps({
                "method": req.method, "url": _request_target(req),
                "path": req.path, "query": req.query,
                "headers": dict(req.fields),
                "bodyBytes": len(body), "maxBodyBytes": self.site.max_bytes,
            }, separators=(",", ":")).encode("utf-8") + b"\n"
            command = [str(self.node), "--max-old-space-size=128",
                       str(Path(__file__).with_name("node_worker.mjs")), str(self.node_app)]
            # V8 reserves a large virtual address cage; an RLIMIT_AS cap would
            # prevent startup. Its JS heap and output/time are bounded here;
            # use OS isolation for a total process/container memory ceiling.
            output = self._process(command, {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                                   (request, body), memory_limit=0)
            return self._parse_output(output, req.method)
        except (TimeoutError, subprocess.TimeoutExpired):
            return response(504, b"Application handler timed out")
        except (OSError, ValueError, ProtocolError, subprocess.SubprocessError):
            return response(502, b"JavaScript handler failure")

    def _process(self, command, env, body: bytes | tuple[bytes, ...], *, pass_fds=(), memory_limit=_CGI_MEMORY) -> bytes:
        """Bound both pipe directions; always terminate the worker's process group.

        A tiny separate Python process applies rlimits before exec. This avoids
        preexec_fn's unsafe fork-time callback in multithreaded parent processes.
        """
        wrapper = Path(__file__).with_name("process_worker.py")
        launcher, entry = sys.executable, str(wrapper)
        if getattr(sys, "frozen", False):
            from .bundle import bundle_root
            root = bundle_root()
            if root is None:
                raise ValueError("frozen worker requires a complete QCS bundle")
            # The frozen ELF loader itself needs bundled shared libraries before
            # Python can start. Reuse our trusted launcher after sanitizing the
            # environment; never copy an ambient LD_LIBRARY_PATH into workers.
            launcher, entry = str(root / "bin/qcs"), "__worker__"
        launch = [launcher, entry, str(max(1, math.ceil(self.timeout))),
                  str(memory_limit), *command]
        proc = subprocess.Popen(
            launch, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=self.site.root, env=env, close_fds=True, pass_fds=pass_fds, start_new_session=True,
        )
        output = bytearray()
        # Metadata and body are separate views. Avoid Base64 expansion or a
        # second full-body concatenation for the Node worker's private input.
        inputs = [memoryview(part) for part in (body if isinstance(body, tuple) else (body,)) if part]
        write_part = write_at = 0
        deadline = time.monotonic() + self.timeout
        try:
            with selectors.DefaultSelector() as poll:
                os.set_blocking(proc.stdout.fileno(), False)
                os.set_blocking(proc.stdin.fileno(), False)
                poll.register(proc.stdout, selectors.EVENT_READ)
                if inputs:
                    poll.register(proc.stdin, selectors.EVENT_WRITE)
                else:
                    proc.stdin.close()
                while poll.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("application timeout")
                    for key, _ in poll.select(min(remaining, 0.05)):
                        if key.fileobj is proc.stdout:
                            chunk = os.read(proc.stdout.fileno(), 65536)
                            if not chunk:
                                poll.unregister(proc.stdout)
                            else:
                                output.extend(chunk)
                                if len(output) > self.site.max_bytes + MAX_CGI_HEADER:
                                    raise ValueError("application output exceeds QLH1 bound")
                        else:
                            try:
                                written = os.write(proc.stdin.fileno(), inputs[write_part][write_at:write_at + 65536])
                            except BrokenPipeError:
                                written = 0
                            write_at += written
                            if write_at >= len(inputs[write_part]):
                                write_part += 1
                                write_at = 0
                            if written == 0 or write_part == len(inputs):
                                poll.unregister(proc.stdin)
                                proc.stdin.close()
                if proc.wait(timeout=max(0.001, deadline - time.monotonic())):
                    raise ValueError("application returned failure")
                return bytes(output)
        finally:
            # Descendants can close their pipe handles and outlive a successful
            # parent. Clean up the group on success as well as failure/timeout.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            for stream in (proc.stdin, proc.stdout):
                if stream and not stream.closed:
                    stream.close()

    def _parse_output(self, data: bytes, method: str) -> Response:
        boundaries = [(data.find(sep), sep) for sep in (b"\r\n\r\n", b"\n\n")]
        boundaries = [(at, sep) for at, sep in boundaries if 0 <= at <= MAX_CGI_HEADER]
        if not boundaries:
            raise ProtocolError("CGI response missing headers")
        at, sep = min(boundaries, key=lambda boundary: boundary[0])
        head, body = data[:at], data[at + len(sep):]
        if len(body) > self.site.max_bytes:
            raise ProtocolError("CGI body too large")
        status = None
        declared_length = None
        headers = []
        for raw in head.replace(b"\r\n", b"\n").split(b"\n"):
            if not raw or b":" not in raw:
                raise ProtocolError("invalid CGI response header")
            name, value = raw.split(b":", 1)
            try:
                name = name.decode("ascii").lower()
                value = value.strip(b" \t").decode("ascii")
            except UnicodeError as error:
                raise ProtocolError("non-ASCII CGI header") from error
            if name == "status":
                if status is not None or not re.fullmatch(r"[2-5][0-9][0-9](?: [\x20-\x7e]*)?", value):
                    raise ProtocolError("invalid or duplicate CGI status")
                status = int(value[:3])
            elif name == "content-length":
                if declared_length is not None or not re.fullmatch(r"0|[1-9][0-9]{0,18}", value):
                    raise ProtocolError("invalid CGI content length")
                declared_length = int(value)
            elif name == "transfer-encoding":
                raise ProtocolError("CGI transfer encoding is not supported")
            elif name not in _HOP_FIELDS | {"server"}:
                headers.append((name, value))
        if status is None:
            status = 302 if any(name == "location" for name, _ in headers) else 200
        if not any(name == "content-type" for name, _ in headers) and status not in (204, 205, 304):
            headers.append(("content-type", "text/html; charset=utf-8"))
        length = len(body)
        if status == 204:
            body = b""
        elif status == 205:
            body = b""
            headers.append(("content-length", "0"))
        elif status == 304:
            body = b""
            if declared_length is not None:
                headers.append(("content-length", str(declared_length)))
        elif method == "HEAD":
            if body and declared_length is not None and declared_length != length:
                raise ProtocolError("mismatched CGI content length")
            headers.append(("content-length", str(declared_length if declared_length is not None else length)))
            body = b""
        else:
            if declared_length is not None and declared_length != length:
                raise ProtocolError("mismatched CGI content length")
            headers.append(("content-length", str(length)))
        headers = tuple(sorted(headers, key=lambda field: field[0]))
        fields_encode(headers, response=True)
        return Response(status, headers, body)
