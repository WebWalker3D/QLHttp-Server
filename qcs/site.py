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

"""Bounded static content with descriptor-relative, no-follow file access.

The complete selected resource remains bounded by ``max_bytes`` even for a
Range request. ETags describe the full resource's SHA-256, never its filename
or the selected range. Multipart ranges and unbounded streaming are not offered.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
import hashlib
import mimetypes
import os
import re
import stat
from urllib.parse import quote


# JavaScript and .mjs modules can be browser assets. Server-side entrypoints
# must live outside the document root; file extensions are not a sandbox.
_PRIVATE_SUFFIXES = (
    ".php", ".php3", ".php4", ".php5", ".php7", ".php8", ".phtml", ".phar",
    ".cgi", ".py", ".pyc", ".pyo", ".rb", ".pl", ".sh", ".rs", ".c",
    ".h", ".cpp", ".hpp", ".go", ".java", ".class", ".cjs", ".node",
    ".pem", ".key", ".pub", ".ini", ".toml", ".env", ".sql", ".sqlite",
    ".sqlite3", ".db", ".inc", ".yaml", ".yml", ".conf", ".config", ".log",
    ".bak", ".backup", ".old", ".orig", ".save", ".swp", ".swo", "~",
    ".sqlite-wal", ".sqlite-shm", ".sqlite-journal", ".sqlite3-wal",
    ".sqlite3-shm", ".sqlite3-journal", ".db-wal", ".db-shm", ".db-journal",
)
_PRIVATE_NAMES = frozenset({
    "package.json", "package-lock.json", "npm-shrinkwrap.json", "composer.json",
    "composer.lock", "yarn.lock", "pnpm-lock.yaml", "gemfile", "gemfile.lock",
    "dockerfile", "makefile", "requirements.txt", "pipfile", "pipfile.lock",
})
_ENTITY_TAG = re.compile(r'(?:W/)?"[\x21\x23-\x7e]*"')


@dataclass(frozen=True)
class Response:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes

    def with_head(self):
        """Suppress the body while retaining its metadata and repeated cookies."""
        headers = [(name, value) for name, value in self.headers if name != "content-length"]
        lengths = [value for name, value in self.headers if name == "content-length"]
        if self.status not in (204, 304):
            length = str(len(self.body)) if self.body or not lengths else lengths[0]
            if self.status == 205:
                length = "0"
            headers.append(("content-length", length))
        elif self.status == 304 and lengths:
            headers.append(("content-length", lengths[0]))
        return Response(self.status, tuple(sorted(headers, key=lambda field: field[0])), b"")


def response(status: int, body: bytes = b"", mime="text/plain; charset=utf-8", extra=None) -> Response:
    """Build a canonical response, preserving repeated fields supplied by a handler."""
    fields = [("content-type", mime)]
    if status not in (204, 304):
        fields.append(("content-length", str(len(body))))
    if extra:
        additional = list(extra.items()) if hasattr(extra, "items") else list(extra)
        replaced = {name for name, _ in additional}
        fields = [(name, value) for name, value in fields if name not in replaced]
        fields.extend(additional)
    return Response(status, tuple(sorted(fields, key=lambda field: field[0])), body)


def _private_resource(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    # Appending .txt/.gz/.disabled must not turn source or secrets into assets.
    while name:
        if name in _PRIVATE_NAMES or name.endswith(_PRIVATE_SUFFIXES):
            return True
        if "." not in name:
            break
        name = name.rsplit(".", 1)[0]
    return False


def _etag_matches(value: str, selected: str, *, weak: bool) -> bool:
    value = value.strip()
    if value == "*":
        return True
    at = 0
    matches = []
    while at < len(value):
        match = _ENTITY_TAG.match(value, at)
        if match is None:
            return False
        matches.append(match.group())
        at = match.end()
        while at < len(value) and value[at] in " \t":
            at += 1
        if at == len(value):
            break
        if value[at] != ",":
            return False
        at += 1
        while at < len(value) and value[at] in " \t":
            at += 1
        if at == len(value):
            return False
    return any((tag.removeprefix("W/") if weak else tag) == selected for tag in matches)


def _date_seconds(value: str) -> int | None:
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is not None:
            return int(date.timestamp())
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _single_range(value: str, size: int):
    """Return an inclusive range, False for unsatisfiable, or None to ignore.

    Ignoring malformed/unsupported/multiple ranges requests the full response,
    as allowed by HTTP semantics. Arbitrarily long decimal strings are bounded
    before conversion and cannot trigger Python's integer conversion limit.
    """
    match = re.fullmatch(r"(?i:bytes)=([0-9]*)-([0-9]*)", value.strip())
    if match is None or not any(match.groups()):
        return None
    first, last = match.groups()
    # Every supported file fits in 64 bits. Larger integers are still parsed
    # correctly for range comparisons by saturating at an out-of-bounds value.
    def number(raw):
        digits = raw.lstrip("0") or "0"
        return size + 1 if len(digits) > 20 else int(digits)
    if not first:
        suffix = number(last)
        if suffix == 0 or size == 0:
            return False
        return max(0, size - suffix), size - 1
    start = number(first)
    end = number(last) if last else size - 1
    if last and end < start:
        return None
    if start >= size:
        return False
    return start, min(end, size - 1)


class Site:
    def __init__(self, root, index=("index.html", "index.htm"), max_bytes=8_388_608):
        self.root = os.path.abspath(os.fspath(root))
        self.index = tuple(index)
        self.max_bytes = max_bytes
        if not os.path.isdir(self.root):
            raise ValueError("site root does not exist")
        if type(max_bytes) is not int or max_bytes < 1:
            raise ValueError("invalid static resource bound")
        if not self.index or any(
            not isinstance(name, str) or not name or name.startswith(".")
            or "/" in name or "\\" in name or "\0" in name for name in self.index
        ):
            raise ValueError("unsafe index")

    def _open(self, path: str):
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path or "\\" in path:
            raise ValueError("invalid path")
        parts = [part for part in path.split("/") if part]
        if any(part.startswith(".") for part in parts):
            raise PermissionError("hidden or parent path")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(self.root, flags | os.O_DIRECTORY)
        try:
            for at, segment in enumerate(parts):
                segment_flags = flags | (os.O_DIRECTORY if at < len(parts) - 1 else 0)
                nxt = os.open(segment, segment_flags, dir_fd=fd)
                os.close(fd)
                fd = nxt
            info = os.fstat(fd)
            if path.endswith("/") and not stat.S_ISDIR(info.st_mode):
                raise NotADirectoryError(path)
            if stat.S_ISDIR(info.st_mode):
                for index in self.index:
                    try:
                        other = os.open(index, flags, dir_fd=fd)
                    except FileNotFoundError:
                        continue
                    os.close(fd)
                    fd = other
                    path = path.rstrip("/") + "/" + index
                    break
                else:
                    raise FileNotFoundError("index unavailable")
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise PermissionError("not a regular file")
            return fd, info, path
        except BaseException:
            os.close(fd)
            raise

    def open_for_handler(self, path: str):
        """Return (owned fd, stat, route) for the exact file validated by QCS.

        A handler must keep the descriptor open until it has launched the child
        with the descriptor inherited. Closing it and reopening the pathname
        reintroduces a race when the document root can be modified.
        """
        return self._open(path)

    def resolve_for_handler(self, path: str):
        """Legacy path lookup; use open_for_handler for executable file access."""
        fd, _, matched = self._open(path)
        os.close(fd)
        return os.path.join(self.root, matched.lstrip("/")), matched

    def read(self, path: str, method: str = "GET", headers=(), query: str = "") -> Response:
        if method not in ("GET", "HEAD"):
            return response(405, b"Method Not Allowed", extra={"allow": "GET, HEAD"})
        result = self._read(path, method, headers, query)
        return result.with_head() if method == "HEAD" else result

    def _read(self, path: str, method: str, headers, query: str) -> Response:
        if _private_resource(path):
            return response(404, b"Not Found")
        try:
            fd, info, name = self._open(path)
        except (FileNotFoundError, NotADirectoryError):
            return response(404, b"Not Found")
        except (PermissionError, ValueError, OSError):
            return response(403, b"Forbidden")
        try:
            # Check the resolved name too: / can select index.php or a backup.
            if _private_resource(name):
                return response(404, b"Not Found")
            if name != path and not path.endswith("/"):
                location = quote("/" + "/".join(part for part in path.split("/") if part), safe="/-._~") + "/"
                if query:
                    location += "?" + query
                return response(308, b"", extra={"location": location})
            if info.st_size > self.max_bytes:
                return response(413, b"Resource exceeds configured QLHttp body cap")
            digest = hashlib.sha256()
            data = bytearray()
            while len(data) < info.st_size:
                piece = os.read(fd, min(65536, info.st_size - len(data)))
                if not piece:
                    break
                digest.update(piece)
                data.extend(piece)
            after = os.fstat(fd)
            before_key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            after_key = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            if len(data) != info.st_size or before_key != after_key:
                return response(409, b"Resource changed while reading")
        except OSError:
            return response(403, b"Forbidden")
        finally:
            os.close(fd)
        etag = '"' + digest.hexdigest() + '"'
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime += "; charset=utf-8"
        modified = int(info.st_mtime)
        last = format_datetime(datetime.fromtimestamp(modified, timezone.utc), usegmt=True)
        req = dict(headers)
        extra = {"etag": etag, "last-modified": last, "cache-control": "no-cache", "accept-ranges": "bytes", "x-content-type-options": "nosniff"}
        if "if-match" in req:
            if not _etag_matches(req["if-match"], etag, weak=False):
                return response(412, b"Precondition Failed", extra=extra)
        elif "if-unmodified-since" in req:
            date = _date_seconds(req["if-unmodified-since"])
            if date is not None and modified > date:
                return response(412, b"Precondition Failed", extra=extra)
        if "if-none-match" in req:
            if _etag_matches(req["if-none-match"], etag, weak=True):
                return Response(304, tuple(sorted(extra.items())), b"")
        elif "if-modified-since" in req:
            date = _date_seconds(req["if-modified-since"])
            if date is not None and modified <= date:
                return Response(304, tuple(sorted(extra.items())), b"")
        selected = None
        if method == "GET" and "range" in req:
            validator = req.get("if-range")
            if validator is None or validator == etag or _date_seconds(validator) == modified:
                selected = _single_range(req["range"], len(data))
        if selected is False:
            return response(416, b"Range Not Satisfiable", extra={**extra, "content-range": f"bytes */{len(data)}"})
        if selected is not None:
            start, end = selected
            extra["content-range"] = f"bytes {start}-{end}/{len(data)}"
            return response(206, bytes(data[start:end + 1]), mime, extra)
        return response(200, bytes(data), mime, extra)
