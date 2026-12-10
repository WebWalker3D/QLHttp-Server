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

"""Build pinned upstream PHP-CGI with an embedded timezone database.

Build dependencies are required on the builder only. The resulting interpreter
has the selected PHP extensions built in and does not use PHP-FPM.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request

VERSION = "8.4.27"
SOURCE_SHA256 = "dcf93923b0e38e0d5252b25b796520b5a47761a08b3488b6d0b5d1115764d3f0"
OPTIONS = (
    "--disable-all", "--enable-cgi", "--disable-cli", "--disable-phpdbg",
    "--disable-fpm", "--disable-opcache", "--without-pear",
    "--with-config-file-path=/nonexistent/qcs-php",
    "--with-config-file-scan-dir=/nonexistent/qcs-php-scan",
    "--enable-session", "--enable-filter", "--enable-ctype", "--enable-fileinfo",
    "--enable-tokenizer", "--enable-mbstring", "--enable-intl", "--enable-exif",
    "--enable-phar", "--enable-bcmath", "--enable-pdo", "--enable-mysqlnd",
    "--with-mysqli=mysqlnd", "--with-pdo-mysql=mysqlnd", "--with-pdo-sqlite",
    "--with-sqlite3", "--with-libxml", "--enable-dom", "--enable-simplexml",
    "--enable-xml", "--enable-xmlreader", "--enable-xmlwriter", "--enable-soap",
    "--with-xsl", "--with-curl", "--with-openssl", "--with-zlib", "--with-zip",
    "--with-sodium", "--with-password-argon2", "--with-iconv", "--enable-gd",
    "--with-jpeg", "--with-freetype", "--with-webp",
)
PROBE = b'''<?php echo json_encode(["version"=>PHP_VERSION,
"timezone_database"=>timezone_version_get(),"modules"=>get_loaded_extensions(),
"epoch"=>gmdate("c",0)]);'''


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def extract_verified(archive, destination, version, expected_hash):
    """Reject altered archives and escaping/special entries before extraction."""
    archive, destination = Path(archive), Path(destination)
    if sha256(archive) != expected_hash:
        raise ValueError("PHP source checksum mismatch")
    expected_root = "php-" + version
    with tarfile.open(archive, "r:*") as source:
        members = source.getmembers()
        if sum(member.size for member in members) > 1024 * 1024 * 1024:
            raise ValueError("PHP source archive exceeds extraction bound")
        for member in members:
            path = PurePosixPath(member.name)
            if (path.is_absolute() or ".." in path.parts or not path.parts
                    or path.parts[0] != expected_root or member.isdev() or member.isfifo()):
                raise ValueError("unsafe PHP source archive path or type")
        if not hasattr(tarfile, "data_filter"):
            raise ValueError("source extraction requires Python with tarfile.data_filter")
        destination.mkdir(parents=True)
        source.extractall(destination, filter="data")
    return destination / expected_root


def validate_runtime(info, expected_version=None):
    if not isinstance(info, dict) or not isinstance(info.get("modules"), list):
        raise ValueError("invalid PHP runtime probe")
    if expected_version and info.get("version") != expected_version:
        raise ValueError("PHP source/runtime version mismatch")
    database = info.get("timezone_database")
    if not isinstance(database, str) or not database or database == "0.system":
        raise ValueError("PHP requires a host timezone database; use upstream PHP with embedded timezone data")
    if "epoch" in info and info["epoch"] != "1970-01-01T00:00:00+00:00":
        raise ValueError("PHP embedded timezone/date probe failed")
    return info


def probe_runtime(program, *, environment=None, expected_version=None):
    result = subprocess.run([str(program), "-n", "-q"], input=PROBE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=environment, timeout=30, check=True)
    try:
        info = json.loads(result.stdout)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("PHP portability probe returned invalid JSON") from error
    return validate_runtime(info, expected_version)


def build(args):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        raise ValueError("invalid PHP version")
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256):
        raise ValueError("invalid PHP source SHA-256")
    if not 1 <= args.jobs <= 64:
        raise ValueError("invalid compiler job count")
    output = Path(args.output).absolute()
    if output.exists() or output.is_symlink():
        raise ValueError("PHP build output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    url = "https://www.php.net/distributions/php-" + args.version + ".tar.xz"
    with tempfile.TemporaryDirectory(prefix="qcs-php-build-", dir=output.parent) as work:
        work = Path(work)
        archive = Path(args.archive).resolve(strict=True) if args.archive else work / "php.tar.xz"
        if not args.archive:
            with urllib.request.urlopen(url, timeout=60) as response, archive.open("wb") as target:
                shutil.copyfileobj(response, target)
        source = extract_verified(archive, work / "source", args.version, args.sha256)
        stage = work / "install"
        options = ["--prefix=" + str(stage), *OPTIONS]
        subprocess.run([str(source / "configure"), *options], cwd=source, check=True)
        subprocess.run(["make", "-j" + str(args.jobs)], cwd=source, check=True)
        subprocess.run(["make", "install"], cwd=source, check=True)
        info = probe_runtime(stage / "bin/php-cgi", expected_version=args.version)
        shutil.copyfile(source / "LICENSE", stage / "LICENSE")
        for path in sorted(source.rglob("*")):
            if path.is_file() and path.name.lower().startswith(("license", "copying", "notice", "copyright")):
                target = stage / "licenses" / path.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
        manifest = {"schema": "qcs-php-source-v1", "version": args.version,
                    "url": url, "sha256": args.sha256, "configure_options": list(OPTIONS),
                    "runtime": info,
                    "compiler": subprocess.run(["cc", "--version"], check=True,
                        capture_output=True, text=True).stdout.splitlines()[0]}
        (stage / "source.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        stage.rename(output)
    return info


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--sha256", default=SOURCE_SHA256)
    parser.add_argument("--archive", help="use a previously downloaded source archive with the same pinned hash")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        info = build(args)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"PHP build failed: {error}", file=__import__("sys").stderr)
        return 1
    print(json.dumps({"output": str(Path(args.output).absolute()), **info}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
