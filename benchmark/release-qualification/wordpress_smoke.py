# SPDX-License-Identifier: CPAL-1.0
"""Exercise a disposable WordPress installation through an encrypted QCS session."""
import argparse
import base64
from hashlib import sha256
from html.parser import HTMLParser
from http.cookies import SimpleCookie
import json
from pathlib import Path
import secrets
import socket
from urllib.parse import urlencode, urlsplit

from qcs.cli import _transport
from qcs.client import Client
from qcs.config import load


class Inputs(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.values = {}
        self.feed(body.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and fields.get("name"):
            self.values.setdefault(fields["name"], fields.get("value", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("--update-diagnostics", type=Path)
    args = parser.parse_args()
    cfg = load(args.config)
    session, identity, peer = _transport(cfg)
    cookies = SimpleCookie()

    def exercise(client):
        def fetch(target, *, form=None, body=b"", content_type=None, want=(200,)):
            parsed = urlsplit(target)
            if parsed.netloc and parsed.hostname != "demo.ql":
                raise ValueError("WordPress redirected outside the fixture")
            target = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
            fields = []
            if cookies:
                fields.append(("cookie", "; ".join(f"{key}={item.coded_value}" for key, item in cookies.items())))
            if form is not None:
                body = urlencode(form).encode()
                content_type = "application/x-www-form-urlencoded"
            if content_type:
                fields.append(("content-type", content_type))
            status, response_fields, result = client.request(target, "POST" if body else "GET",
                                                              body, tuple(fields), 55)
            for field, value in response_fields:
                if field == "set-cookie":
                    cookies.load(value)
            digest = sha256(result).hexdigest()
            print(json.dumps(dict(path=parsed.path, status=status, bytes=len(result), sha256=digest)), flush=True)
            if status not in want:
                raise AssertionError(f"{parsed.path}: expected {want}, got {status}, body {result[:140]!r}")
            return dict(response_fields), result

        username = "qcs_acceptance"
        password = secrets.token_urlsafe(32)
        fetch("/wp-admin/install.php?step=1")
        _, installed = fetch("/wp-admin/install.php?step=2", form=dict(
            weblog_title="QCS release fixture", user_name=username, admin_password=password,
            admin_password2=password, admin_email="qcs@example.invalid", blog_public="0",
            language="en_US",
        ))
        assert b"WordPress has been installed" in installed
        fetch("/wp-login.php")
        fields, _ = fetch("/wp-login.php", form=dict(log=username, pwd=password,
                          redirect_to="https://demo.ql/wp-admin/", testcookie="1"), want=(302, 303))
        assert any(name.startswith("wordpress_logged_in_") for name in cookies)
        _, dashboard = fetch(fields["location"])
        assert b"Dashboard" in dashboard

        _, media = fetch("/wp-admin/media-new.php")
        nonce = Inputs(media).values["_wpnonce"]
        marker = secrets.token_hex(16)
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7XcAAAAASUVORK5CYII="
        )
        multipart = bytearray()
        for key, value in (("action", "upload-attachment"), ("_wpnonce", nonce)):
            multipart += f'--{marker}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        multipart += (
            f'--{marker}\r\nContent-Disposition: form-data; name="async-upload"; filename="qcs-fixture.png"\r\n'
            'Content-Type: image/png\r\n\r\n'
        ).encode() + png + f"\r\n--{marker}--\r\n".encode()
        _, uploaded = fetch("/wp-admin/async-upload.php", body=bytes(multipart),
                            content_type=f"multipart/form-data; boundary={marker}")
        upload = json.loads(uploaded)
        assert upload["success"], upload.get("data")
        _, image = fetch(upload["data"]["url"])
        assert image == png

        _, page = fetch("/wp-admin/update-core.php")
        update = Inputs(page).values
        assert update["version"] == "7.2"
        _, result = fetch("/wp-admin/update-core.php?action=do-core-upgrade", form=dict(
            _wpnonce=update["_wpnonce"], version=update["version"], locale=update["locale"], upgrade="1",
        ))
        if "$wp_version = '7.2';" not in (args.root / "wp-includes/version.php").read_text():
            if args.update_diagnostics:
                args.update_diagnostics.write_bytes(result)
            raise AssertionError("WordPress core version did not change to 7.2")
        assert "$wp_version = '7.2';" in (args.root / "wp-includes/version.php").read_text()
        fields, updated = fetch("/wp-admin/index.php", want=(200, 302))
        if "location" in fields:
            assert urlsplit(fields["location"]).path == "/wp-admin/upgrade.php"
            _, migration = fetch(fields["location"])
            assert b"Update WordPress Database" in migration
            _, migration = fetch("/wp-admin/upgrade.php?step=1")
            assert b"Update Complete" in migration
            _, updated = fetch("/wp-admin/index.php")
        assert b"Dashboard" in updated
        _, image = fetch(upload["data"]["url"])
        assert image == png
        print(json.dumps(dict(passed=["install", "login", "upload", "byte-verification", "core-update",
                                      "post-update-login-state", "post-update-media"], wordpress="7.2")))

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        with session.connect(sock, (cfg.bind, cfg.port), identity, peer, 10, suite=cfg.crypto_suite) as link:
            exercise(Client(link, cfg.profile))


if __name__ == "__main__":
    main()
