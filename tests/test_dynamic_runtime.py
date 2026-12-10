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

import os
from pathlib import Path
import shutil
import shlex
import signal
import tempfile
import subprocess
import sys
import time
import tracemalloc
from types import SimpleNamespace
import unittest
from unittest import mock

from qcs.handlers import Handlers
from qcs.protocol import ProtocolError
from qcs.site import Site


class RuntimeFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "site"
        self.root.mkdir()
        (self.root / "cgi-bin").mkdir()
        self.site = Site(self.root, index=("index.php", "index.html"))

    def request(self, path="/cgi-bin/app.cgi", method="GET", query="", fields=(), target=""):
        return SimpleNamespace(path=path, method=method, query=query, fields=fields, target=target)

    def executable(self, name, text, outside=False):
        path = (self.base if outside else self.root) / name
        path.write_text(text)
        path.chmod(0o700)
        return path


class DynamicSemanticsTests(RuntimeFixture):
    def test_cookie_order_survives_canonicalization(self):
        output = Handlers(self.site)._parse_output(
            b"Set-Cookie: session=z; Path=/\nSet-Cookie: session=a; Path=/\n\nok", "GET"
        )
        self.assertEqual([v for k, v in output.headers if k == "set-cookie"],
                         ["session=z; Path=/", "session=a; Path=/"])

    def test_location_without_status_is_redirect(self):
        output = Handlers(self.site)._parse_output(b"Location: /login\n\n", "GET")
        self.assertEqual(output.status, 302)

    def test_explicit_status_overrides_redirect_default(self):
        output = Handlers(self.site)._parse_output(b"Status: 307 Redirect\nLocation: /login\n\n", "GET")
        self.assertEqual(output.status, 307)

    def test_head_preserves_computed_length(self):
        output = Handlers(self.site)._parse_output(b"Content-Type: text/plain\n\nhello", "HEAD")
        self.assertEqual(output.body, b"")
        self.assertEqual(dict(output.headers)["content-length"], "5")

    def test_head_preserves_cgi_declared_representation_length(self):
        output = Handlers(self.site)._parse_output(b"Content-Type: text/plain\nContent-Length: 123\n\n", "HEAD")
        self.assertEqual(output.body, b"")
        self.assertEqual(dict(output.headers)["content-length"], "123")

    def test_mismatched_content_length_is_rejected(self):
        with self.assertRaises(ProtocolError):
            Handlers(self.site)._parse_output(b"Content-Length: 30\n\nshort", "GET")

    def test_duplicate_status_is_rejected(self):
        with self.assertRaises(ProtocolError):
            Handlers(self.site)._parse_output(b"Status: 200 OK\nStatus: 403 Forbidden\n\n", "GET")

    def test_chunked_cgi_output_is_rejected(self):
        with self.assertRaises(ProtocolError):
            Handlers(self.site)._parse_output(b"Transfer-Encoding: chunked\n\n0\n\n", "GET")

    def test_empty_success_has_zero_content_length(self):
        output = Handlers(self.site)._parse_output(b"Content-Type: text/plain\n\n", "GET")
        self.assertEqual(dict(output.headers)["content-length"], "0")

    def test_missing_cgi_returns_not_found(self):
        output = Handlers(self.site, cgi_dir="/cgi-bin").dispatch(self.request(), b"")
        self.assertEqual(output.status, 404)

    def test_missing_php_returns_not_found(self):
        binary = self.executable("php-cgi", "#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\nnever'\n", outside=True)
        output = Handlers(self.site, php_cgi=binary).dispatch(self.request("/missing.php"), b"")
        self.assertEqual(output.status, 404)

    def test_php_directory_index_is_executed(self):
        (self.root / "index.php").write_text("<?php echo 'secret source';")
        binary = self.executable("php-cgi", "#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\n'; printf '%s|%s' \"$SCRIPT_NAME\" \"$REQUEST_URI\"\n", outside=True)
        output = Handlers(self.site, php_cgi=binary).dispatch(self.request("/", query="a=1"), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"/index.php|/?a=1")

    def test_php_front_controller_keeps_original_target(self):
        (self.root / "index.php").write_text("<?php")
        binary = self.executable("php-cgi", "#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\n'; printf '%s|%s|%s' \"$SCRIPT_NAME\" \"$REQUEST_URI\" \"$QUERY_STRING\"\n", outside=True)
        output = Handlers(self.site, php_cgi=binary, php_front_controller="/index.php").dispatch(
            self.request("/hello world", query="x=%20", target="/hello%20world?x=%20"), b""
        )
        self.assertEqual(output.body, b"/index.php|/hello%20world?x=%20|x=%20")

    def test_custom_headers_forwarded_without_http_proxy(self):
        self.executable("cgi-bin/app.cgi", "#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\n'; printf '%s|%s|%s' \"$HTTP_X_API_KEY\" \"$HTTP_ORIGIN\" \"$HTTP_PROXY\"\n")
        output = Handlers(self.site, cgi_dir="/cgi-bin").dispatch(self.request(fields=(
            ("origin", "ql://example.test"), ("proxy", "bad"), ("x-api-key", "token")
        )), b"")
        self.assertEqual(output.body, b"token|ql://example.test|")

    def test_head_error_never_sends_body(self):
        (self.root / "cgi-bin" / "app.cgi").write_text("not executable")
        output = Handlers(self.site, cgi_dir="/cgi-bin").dispatch(self.request(method="HEAD"), b"")
        self.assertEqual(output.status, 403)
        self.assertEqual(output.body, b"")

    def test_timeout_is_gateway_timeout(self):
        self.executable("cgi-bin/app.cgi", "#!/bin/sh\nsleep 5\n")
        output = Handlers(self.site, cgi_dir="/cgi-bin", timeout=0.1).dispatch(self.request(), b"")
        self.assertEqual(output.status, 504)

    def test_successful_worker_cleans_up_detached_descendant(self):
        self.executable("cgi-bin/app.cgi", "#!/bin/sh\nsleep 30 </dev/null >/dev/null 2>&1 &\nprintf '%s' \"$!\" > descendant.pid\nprintf 'Content-Type: text/plain\\n\\nok'\n")
        output = Handlers(self.site, cgi_dir="/cgi-bin").dispatch(self.request(), b"")
        self.assertEqual(output.body, b"ok")
        pid = int((self.root / "descendant.pid").read_text())
        def alive():
            try:
                return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
            except (FileNotFoundError, ProcessLookupError):
                return False
        def cleanup():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 1
        while alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(alive(), "CGI left a live descendant after completing")

    def test_frozen_worker_launches_through_its_trusted_bundle_wrapper(self):
        bundle = self.base / "bundle with spaces"
        (bundle / "bin").mkdir(parents=True)
        (bundle / "lib/qcs").mkdir(parents=True)
        (bundle / "runtimes/lib").mkdir(parents=True)
        (bundle / "manifest.json").write_text("{}")
        core = bundle / "lib/qcs/qcs-core"
        worker = Path(__import__("qcs.process_worker", fromlist=["__file__"]).__file__).resolve()
        core.write_text("#!/bin/sh\nset -eu\n[ \"${LD_LIBRARY_PATH:-}\" = " + shlex.quote(str(bundle / "runtimes/lib")) + " ] || exit 127\n[ \"$1\" = __worker__ ] || exit 126\nshift\nexec " + shlex.quote(sys.executable) + " " + shlex.quote(str(worker)) + " \"$@\"\n")
        core.chmod(0o700)
        launcher = bundle / "bin/qcs"
        launcher.write_text("#!/bin/sh\nset -eu\nLD_LIBRARY_PATH=" + shlex.quote(str(bundle / "runtimes/lib")) + "\nexport LD_LIBRARY_PATH\nexec " + shlex.quote(str(core)) + " \"$@\"\n")
        launcher.chmod(0o700)
        self.executable("cgi-bin/app.cgi", "#!/bin/sh\nprintf 'Content-Type: text/plain\\n\\nfrozen worker'\n")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(core)):
            output = Handlers(self.site, cgi_dir="/cgi-bin").dispatch(self.request(), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"frozen worker")

    def test_frozen_worker_drops_loader_environment_before_cgi_exec(self):
        script = self.executable("cgi-bin/app.cgi", "#!/bin/sh\nprintf '%s|%s|%s' \"${LD_LIBRARY_PATH:-clean}\" \"${LD_LIBRARY_PATH_ORIG:-clean}\" \"${_PYI_APPLICATION_HOME_DIR:-clean}\"\n")
        root = str(Path(__file__).resolve().parents[1])
        program = "import sys; sys.path.insert(0, " + repr(root) + "); sys.frozen=True; from qcs.process_worker import main; main(sys.argv[1:])"
        result = subprocess.run([sys.executable, "-c", program, "5", "536870912", str(script)],
            env={"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": "/nonexistent/qcs/lib", "LD_LIBRARY_PATH_ORIG": "/ambient/path", "_PYI_APPLICATION_HOME_DIR": "/qcs/internal"},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"clean|clean|clean")


@unittest.skipUnless(os.environ.get("QCS_NODE") or shutil.which("node"), "Node runtime unavailable")
class NodeRuntimeTests(RuntimeFixture):
    def app(self, source):
        path = self.base / "app.mjs"
        path.write_text(source)
        return Handlers(self.site, node=Path(os.environ.get("QCS_NODE") or shutil.which("node")), node_app=path, node_route="/api")

    def test_node_executes_async_handler_with_request_body_and_cookies(self):
        app = self.app("export default async (req) => ({status: 201, headers: [['content-type', 'text/plain'], ['set-cookie', 'token=z'], ['set-cookie', 'token=a']], body: Buffer.concat([Buffer.from(req.url + ':'), req.body])});")
        output = app.dispatch(self.request("/api/item", method="POST", query="x=1"), b"payload")
        self.assertEqual(output.status, 201)
        self.assertEqual(output.body, b"/api/item?x=1:payload")
        self.assertEqual([v for k, v in output.headers if k == "set-cookie"], ["token=z", "token=a"])

    def test_node_web_response_and_console_do_not_corrupt_payload(self):
        app = self.app("export default () => { console.log('diagnostic'); return new Response('hello', {status: 202, headers: {'content-type': 'text/plain'}}); };")
        output = app.dispatch(self.request("/api/hello"), b"")
        self.assertEqual(output.status, 202)
        self.assertEqual(output.body, b"hello")

    def test_node_app_failure_is_bounded_gateway_failure(self):
        app = self.app("export default () => {throw new Error('secret')};")
        output = app.dispatch(self.request("/api/hello"), b"")
        self.assertEqual(output.status, 502)
        self.assertNotIn(b"secret", output.body)

    def test_node_route_does_not_capture_similar_prefix(self):
        (self.root / "apiary").write_text("static")
        app = self.app("export default () => ({body: 'dynamic'});")
        output = app.dispatch(self.request("/apiary"), b"")
        self.assertEqual(output.body, b"static")

    def test_node_headers_cannot_inject_response_lines(self):
        app = self.app("export default () => ({headers: {'x-test': 'ok\\nSet-Cookie: injected'}, body: 'bad'});")
        output = app.dispatch(self.request("/api"), b"")
        self.assertEqual(output.status, 502)

    def test_node_head_preserves_length(self):
        app = self.app("export default () => ({body: 'hello'});")
        output = app.dispatch(self.request("/api", method="HEAD"), b"")
        self.assertEqual(output.body, b"")
        self.assertEqual(dict(output.headers)["content-length"], "5")

    def test_node_named_commonjs_handler(self):
        source = self.base / "app.cjs"
        source.write_text("exports.handler = () => ({body: 'commonjs'});")
        app = Handlers(self.site, node=Path(os.environ.get("QCS_NODE") or shutil.which("node")), node_app=source)
        output = app.dispatch(self.request("/api"), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"commonjs")

    def test_node_tiny_stream_chunks_fit_the_body_budget(self):
        app = self.app("export default () => { let n = 2097152; return new Response(new ReadableStream({pull(controller) { if (n--) controller.enqueue(new Uint8Array([65])); else controller.close(); }})); };")
        app.timeout = 15
        output = app.dispatch(self.request("/api"), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"A" * 2097152)

    def test_node_upload_serialization_stays_within_parent_body_budget(self):
        app = self.app("export default (req) => ({body: String(req.body.length)});")
        payload = b"x" * (8 * 1024 * 1024)
        tracemalloc.start()
        try:
            output = app.dispatch(self.request("/api", method="POST"), payload)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"8388608")
        self.assertLess(peak, 20 * 1024 * 1024, "worker serialization exceeded the parent request-copy budget")


@unittest.skipUnless(os.environ.get("QCS_PHP_CGI") or shutil.which("php-cgi"), "PHP-CGI runtime unavailable")
class RealPHPRuntimeTests(RuntimeFixture):
    def php(self, source, *, front=False):
        (self.root / "index.php").write_text("<?php " + source)
        return Handlers(
            self.site, php_cgi=Path(os.environ.get("QCS_PHP_CGI") or shutil.which("php-cgi")),
            php_front_controller="/index.php" if front else None,
        )

    def test_php_parses_real_urlencoded_post_and_index(self):
        app = self.php("header('Content-Type: text/plain'); echo $_POST['name'] . '|' . $_SERVER['SCRIPT_NAME'] . '|' . $_SERVER['REQUEST_URI'];")
        output = app.dispatch(self.request("/", method="POST", query="mode=1", fields=(("content-type", "application/x-www-form-urlencoded"),)), b"name=hello+world")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"hello world|/index.php|/?mode=1")

    def test_php_include_uses_selected_script_directory(self):
        (self.root / "helper.php").write_text("<?php echo 'included';")
        app = self.php("header('Content-Type: text/plain'); require __DIR__ . '/helper.php';")
        output = app.dispatch(self.request("/index.php"), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"included")

    def test_php_front_controller_preserves_url(self):
        app = self.php("header('Content-Type: text/plain'); echo $_SERVER['REQUEST_URI'] . '|' . $_GET['x'];", front=True)
        output = app.dispatch(self.request("/article with space", query="x=value", target="/article%20with%20space?x=value"), b"")
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"/article%20with%20space?x=value|value")

    def test_php_multipart_upload(self):
        app = self.php("header('Content-Type: text/plain'); echo $_POST['title'] . '|' . $_FILES['upload']['name'] . '|' . file_get_contents($_FILES['upload']['tmp_name']);")
        payload = (b"--qcs-boundary\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\nhello\r\n"
                   b"--qcs-boundary\r\nContent-Disposition: form-data; name=\"upload\"; filename=\"note.txt\"\r\nContent-Type: text/plain\r\n\r\nfile-body\r\n--qcs-boundary--\r\n")
        output = app.dispatch(self.request("/index.php", method="POST", fields=(("content-type", "multipart/form-data; boundary=qcs-boundary"),)), payload)
        self.assertEqual(output.status, 200)
        self.assertEqual(output.body, b"hello|note.txt|file-body")

    def test_php_redirect_and_cookie_order(self):
        app = self.php("setcookie('token', 'z', ['path'=>'/']); setcookie('token', 'a', ['path'=>'/']); header('Location: /login');")
        output = app.dispatch(self.request("/index.php"), b"")
        self.assertEqual(output.status, 302)
        self.assertEqual([value for name, value in output.headers if name == "set-cookie"], ["token=z; path=/", "token=a; path=/"])

    def test_php_session_persists_across_worker_processes(self):
        sessions = self.base / "sessions"
        sessions.mkdir()
        path = str(sessions).replace("'", "\\'")
        app = self.php("session_save_path('" + path + "'); session_name('QCSTEST'); session_start(); $_SESSION['count'] = ($_SESSION['count'] ?? 0) + 1; header('Content-Type: text/plain'); echo $_SESSION['count'];")
        first = app.dispatch(self.request("/index.php"), b"")
        self.assertEqual(first.status, 200)
        self.assertEqual(first.body, b"1")
        cookie = next(value for name, value in first.headers if name == "set-cookie").split(";", 1)[0]
        second = app.dispatch(self.request("/index.php", fields=(("cookie", cookie),)), b"")
        self.assertEqual(second.status, 200)
        self.assertEqual(second.body, b"2")
