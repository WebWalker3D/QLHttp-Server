# SPDX-License-Identifier: CPAL-1.0
import base64
import hashlib
import random

HTML = b'''<!doctype html><meta charset="utf-8"><title>Bench gallery</title>
<link rel="stylesheet" href="/main.css"><link rel="stylesheet" href="/gallery.css">
<script type="module" src="/gallery.js"></script><script defer src="/util.js"></script>
<h1>Bench gallery</h1><img src="/tile.png"><img src="/pixel.png">
'''
ASSETS = {
    "/main.css": b"body { font: 1em sans-serif; margin: 2em; }\n",
    "/gallery.css": b"img { width: 12em; image-rendering: pixelated; }\n",
    "/gallery.js": b"document.body.dataset.loaded = 'yes';\n",
    "/util.js": b"document.documentElement.lang = 'en';\n",
}
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a7c8AAAAASUVORK5CYII=")

PHP = r'''<?php
header('Content-Type: application/json');
if (isset($_FILES['file'])) {
    $path = $_FILES['file']['tmp_name'];
    echo '{"sha256":"' . hash_file('sha256', $path) . '","size":' . filesize($path) . '}';
} elseif ($_SERVER['REQUEST_METHOD'] === 'POST') {
    echo json_encode(['message' => $_POST['message']]);
} else {
    echo json_encode(['total' => array_sum(range(1, (int) $_GET['n']))]);
}
'''

APP = """export function respond(url) {
    const n = Number(new URL(url, 'http://localhost').searchParams.get('n'));
    let total = 0;
    for (let i = 1; i <= n; i++) total += i;
    return JSON.stringify({total});
}
export default async function(request) {
    return {status: 200, headers: {'content-type': 'application/json'}, body: respond(request.url)};
}
"""


def digest(body):
    return hashlib.sha256(body).hexdigest()


def make_site(root):
    files = {"/index.html": HTML, "/data.json": b'{"items":[1,2,3],"name":"gallery"}',
             **ASSETS, "/tile.png": PNG, "/pixel.png": PNG}
    for size in (1, 64, 256, 1024, 4096, 8192):
        files[f"/{size}k.bin"] = random.Random(4321 + size).randbytes(size * 1024)
    for name, body in files.items():
        (root / name[1:]).write_bytes(body)
    (root / "app.php").write_text(PHP)
    upload = files["/256k.bin"]
    boundary = "qcs-benchmark-boundary"
    multipart = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="upload.bin"\r\n'
                 'Content-Type: application/octet-stream\r\n\r\n').encode() + upload + f'\r\n--{boundary}--\r\n'.encode()

    def case(path, expected, status=200, header=None, body=None):
        return (path, digest(expected), len(expected), status, header, body)

    static = {name[1:]: [case(name, body)] for name, body in files.items() if name not in ASSETS and not name.endswith(".png")}
    return files, {
        **static,
        "page": [case(name, files[name]) for name in ["/index.html", *ASSETS, "/tile.png", "/pixel.png"]],
        "conditional": [case("/data.json", b"", 304, "If-None-Match: {etag}")],
        "range": [case("/1024k.bin", files["/1024k.bin"][1024:2048], 206, "Range: bytes=1024-2047")],
        "php": [case("/app.php?n=1000", b'{"total":500500}')],
        "form": [case("/app.php", b'{"message":"hello world"}',
                      header="Content-Type: application/x-www-form-urlencoded", body=b"message=hello+world")],
        "multipart": [case("/app.php", f'{{"sha256":"{digest(upload)}","size":{len(upload)}}}'.encode(),
                           header=f"Content-Type: multipart/form-data; boundary={boundary}", body=multipart)],
        "node": [case("/api?n=1000", b'{"total":500500}')],
    }
