# SPDX-License-Identifier: CPAL-1.0
import ctypes as c
import hashlib
import socket
from time import monotonic, perf_counter

from qcs.cli import _transport
from qcs.client import Client
from qcs.config import load


class CurlTiming(c.Structure):
    _fields_ = [(name, c.c_long) for name in ("status", "version", "connections")] + [
        (name, c.c_int64) for name in ("connect", "crypto", "first", "total", "pretransfer")]


CALLBACK = c.CFUNCTYPE(c.c_size_t, c.c_void_p, c.c_size_t, c.c_size_t, c.c_void_p)


class Curl:
    def __init__(self, library, scheme, port, ca, timeout):
        self.lib = c.CDLL(str(library))
        self.lib.bench_new.restype = c.c_void_p
        self.lib.bench_free.argtypes = [c.c_void_p]
        self.lib.bench_request.argtypes = [
            c.c_void_p, c.c_char_p, c.c_int, c.c_int, c.c_char_p,
            c.c_char_p, c.c_long, c.c_char_p, CALLBACK, CALLBACK, c.c_long, c.POINTER(CurlTiming)]
        self.scheme, self.port, self.ca, self.timeout = scheme, port, str(ca).encode(), timeout
        self.handle = self.lib.bench_new()
        if not self.handle:
            raise RuntimeError("curl_easy_init failed")

    def request(self, target, header, payload, fresh):
        body = bytearray()
        fields = {}
        timing = CurlTiming()

        @CALLBACK
        def write(pointer, size, count, _):
            body.extend(c.string_at(pointer, size * count))
            return size * count

        @CALLBACK
        def headers(pointer, size, count, _):
            line = c.string_at(pointer, size * count).decode("latin1").strip()
            if line.startswith("HTTP/"):
                fields.clear()
            key, delim, value = line.partition(":")
            if delim:
                fields[key.lower()] = value.strip()
            return size * count

        url = f"{'http' if self.scheme == 'http' else 'https'}://127.0.0.1:{self.port}{target}"
        start = perf_counter()
        code = self.lib.bench_request(self.handle, url.encode(), self.scheme == "h3", fresh, self.ca,
                                      payload, len(payload or b""), header.encode() if header else None,
                                      write, headers, int(self.timeout * 1000), c.byref(timing))
        elapsed = perf_counter() - start
        error = f"libcurl error {code}" if code else None
        expected_version = 30 if self.scheme == "h3" else 2
        if not error and timing.version != expected_version:
            error = f"unexpected CURLINFO_HTTP_VERSION={timing.version}"
        return fields, dict(status=timing.status, http_version=timing.version, error=error,
                            sha256=hashlib.sha256(body).hexdigest(), response_bytes=len(body),
                            elapsed_s=elapsed, response_s=timing.total / 1e6, ttfb_s=timing.first / 1e6,
                            connect_s=timing.connect / 1e6, crypto_ready_s=timing.crypto / 1e6,
                            pretransfer_s=timing.pretransfer / 1e6, connections=timing.connections)

    def close(self):
        self.lib.bench_free(self.handle)


class ObservedConnection:
    def __init__(self, connection):
        self.connection = connection
        self.first = None

    def __getattr__(self, key):
        return getattr(self.connection, key)

    def poll(self, deadline):
        event = self.connection.poll(deadline)
        if self.first is None and event and event.kind == "StreamData" and event.stream >= 3:
            self.first = perf_counter()
        return event


class ObservedClient(Client):
    def _start(self, deadline):
        initial = not self.started
        super()._start(deadline)
        if initial:
            self.setup = perf_counter()

    def _receipt(self, stream, req, reply_hash, deadline):
        self.complete = perf_counter()
        super()._receipt(stream, req, reply_hash, deadline)


class Quantum:
    def __init__(self, config, timeout):
        self.config = load(config)
        self.session, self.key, self.peer = _transport(self.config)
        self.timeout = timeout
        self.socket = self.client = None

    def request(self, target, header, payload, fresh):
        start = perf_counter()
        connected = None
        setup = None
        error = None
        status, fields, body = None, (), b""
        first = complete = None
        try:
            if self.client is None:
                self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.socket.bind(("127.0.0.1", 0))
                link = self.session.connect(self.socket, ("127.0.0.1", self.config.port), self.key,
                                            self.peer, self.timeout, suite=self.config.crypto_suite)
                connected = perf_counter()
                self.client = ObservedClient(ObservedConnection(link), self.config.profile)
            self.client.connection.first = self.client.complete = self.client.setup = None
            request_fields = ()
            if header:
                key, value = header.split(": ", 1)
                request_fields = ((key.lower(), value),)
            status, fields, body = self.client.request(target, "GET" if payload is None else "POST",
                                                       payload or b"", request_fields, self.timeout)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        elapsed = perf_counter() - start
        if self.client is not None:
            first, complete, setup = self.client.connection.first, self.client.complete, self.client.setup
        close_started = perf_counter()
        if fresh:
            self.close()
        return dict(fields), dict(
            status=status, error=error, sha256=hashlib.sha256(body).hexdigest(), response_bytes=len(body),
            elapsed_s=elapsed, response_s=complete - start if complete else None,
            ttfb_s=first - start if first else None, connect_s=None,
            crypto_ready_s=connected - start if connected else None,
            pretransfer_s=setup - start if setup else None, connections=int(connected is not None),
            teardown_s=perf_counter() - close_started if fresh else None)

    def close(self):
        if self.client is not None:
            link = self.client.connection
            try:
                link.close()
                until = monotonic() + 2
                while not link.closed and link.pending and monotonic() < until:
                    link.poll(min(until, monotonic() + .01))
            except (RuntimeError, OSError, ValueError):
                pass
            self.client = None
        if self.socket is not None:
            self.socket.close()
            self.socket = None
