# SPDX-License-Identifier: CPAL-1.0
"""Deterministic multicontent page with realistic-sized, valid PNG assets."""
import random
import struct
import zlib

from workloads import ASSETS, digest


def chunk(kind, contents):
    payload = kind + contents
    return struct.pack(">I", len(contents)) + payload + struct.pack(">I", zlib.crc32(payload))


def tile(seed, width=480, height=300):
    rng = random.Random(seed)
    raw = bytearray()
    for y in range(height):
        raw.append(1)  # PNG Sub filter.
        previous = (0, 0, 0)
        for x in range(width):
            noise = rng.randrange(16)
            pixel = ((x // 2 + seed * 79 + noise) % 256,
                     (y // 2 + noise * 2 + seed * 47) % 256,
                     ((x + y) // 3 + seed * 15 + noise) % 256)
            raw.extend((a - b) % 256 for a, b in zip(pixel, previous))
            previous = pixel
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def gallery(root):
    images = {f"/tile-{seed}.png": tile(seed) for seed in range(1, 4)}
    tags = "".join(f'<figure><img src="{name}" width="480" height="300" alt="Color study {i}">'
                   f'<figcaption>Color study {i}</figcaption></figure>\n' for i, name in enumerate(images, 1))
    html = ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>Color studies</title><link rel="stylesheet" href="/main.css">'
            '<link rel="stylesheet" href="/gallery.css"><script type="module" src="/gallery.js"></script>'
            '<script defer src="/util.js"></script><h1>Color studies</h1><main>' + tags + '</main></html>\n').encode()
    files = {"/gallery.html": html, **ASSETS, **images}
    files["/gallery.css"] = b'main { display: grid; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); gap: 1rem; }\nimg { max-width: 100%; height: auto; }\n'
    for name, body in files.items():
        (root / name[1:]).write_bytes(body)
    return [(name, digest(body), len(body), 200, None, None) for name, body in files.items()]
