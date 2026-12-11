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

"""Build a Linux onedir QCS distribution from explicitly supplied runtimes.

Run from a trusted build environment. ldd and version probes inspect trusted
executables; this is not a sandbox for arbitrary downloaded code.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
from email.parser import Parser
import hashlib
import importlib.metadata as metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from urllib.parse import quote

REPOSITORY = Path(__file__).resolve().parents[1]
if str(REPOSITORY) not in sys.path:
    sys.path.insert(0, str(REPOSITORY))
from qcs.bundle import verify_bundle, write_manifest
from scripts.build_php import probe_runtime

GLIBC = frozenset({"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0",
                   "librt.so.1", "libresolv.so.2", "libutil.so.1", "libanl.so.1"})
PHP_DEFAULT_EXTENSIONS = (
    "mysqlnd", "pdo", "ctype", "fileinfo", "iconv", "mbstring", "curl", "dom",
    "xml", "simplexml", "xmlreader", "xmlwriter", "xsl", "gd", "intl", "zip",
    "mysqli", "pdo_mysql", "sqlite3", "pdo_sqlite", "exif", "phar", "tokenizer",
)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        while piece := file.read(1024 * 1024):
            digest.update(piece)
    return digest.hexdigest()


def run(command, **kwargs):
    result = subprocess.run([str(item) for item in command], check=True, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
    return result.stdout.strip()


def source_package_url(package, version):
    try:
        distribution = platform.freedesktop_os_release().get("ID")
    except OSError:
        distribution = None
    if distribution == "ubuntu":
        return f"https://launchpad.net/ubuntu/+source/{quote(package, safe='')}/{quote(version, safe='')}"
    return f"https://sources.debian.org/src/{quote(package, safe='')}/{quote(version, safe='')}/"


def executable(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def write_launchers(root):
    """Launch relocated binaries with only their bundled runtime search path."""
    root = Path(root)
    executable(root / "bin/qcs", """#!/bin/sh
set -eu
QCS_BUNDLE_ROOT=$(CDPATH= cd -- "${0%/*}/.." && pwd -P)
export QCS_BUNDLE_ROOT
LD_LIBRARY_PATH="$QCS_BUNDLE_ROOT/runtimes/lib"
export LD_LIBRARY_PATH
exec "$QCS_BUNDLE_ROOT/lib/qcs/qcs-core" "$@"
""")
    executable(root / "runtimes/php/bin/php-cgi", """#!/bin/sh
set -eu
QCS_RUNTIME_ROOT=$(CDPATH= cd -- "${0%/*}/../../.." && pwd -P)
LD_LIBRARY_PATH="$QCS_RUNTIME_ROOT/runtimes/lib"
PHP_INI_SCAN_DIR="$QCS_RUNTIME_ROOT/runtimes/php/ini-scan"
export LD_LIBRARY_PATH PHP_INI_SCAN_DIR
exec "$QCS_RUNTIME_ROOT/runtimes/php/bin/php-cgi.real" -c "$QCS_RUNTIME_ROOT/runtimes/php/php.ini" "$@" -d "extension_dir=$QCS_RUNTIME_ROOT/runtimes/php/extensions"
""")
    executable(root / "runtimes/node/bin/node", """#!/bin/sh
set -eu
QCS_RUNTIME_ROOT=$(CDPATH= cd -- "${0%/*}/../../.." && pwd -P)
LD_LIBRARY_PATH="$QCS_RUNTIME_ROOT/runtimes/lib"
export LD_LIBRARY_PATH
exec "$QCS_RUNTIME_ROOT/runtimes/node/bin/node.real" "$@"
""")


def ldd_dependencies(path, environment):
    output = run(["ldd", path], env=environment)
    if "not found" in output:
        raise ValueError(f"missing runtime library for {path}: {output}")
    dependencies = []
    for line in output.splitlines():
        match = re.match(r"\s*(\S+)\s+=>\s+(/.+?)\s+\(0x[0-9a-f]+\)", line)
        if match:
            name, source = match.groups()
            if name not in GLIBC:
                dependencies.append((name, Path(source).resolve(strict=True)))
    return dependencies


class Licenses:
    """Collect copyright files and record binary package/source provenance."""
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.cache, self.records, self.deb_owners = {}, {}, {}
        self.deb_root = None
        self.distribution_licenses = {}
        self.license_dirs = [Path(path).resolve(strict=True) for path in args.license_dir]
        for name in ("quantum-content-server", "quantum-leap-transport", "cryptography", "cffi", "pycparser", "pyinstaller"):
            distribution = metadata.distribution(name)
            files = []
            for file in distribution.files or ():
                if re.search(r"(?i)(?:license|copying|notice)", str(file)):
                    source = Path(distribution.locate_file(file)).resolve()
                    if source.is_file():
                        files.append(self.copy(source, f"python/{name}/{source.name}"))
            if not files:
                candidate = REPOSITORY / "LICENSE" if name == "quantum-content-server" else None
                if candidate and candidate.is_file():
                    files = [self.copy(candidate, f"python/{name}/LICENSE")]
            if not files:
                raise ValueError(f"missing distribution license: {name}")
            self.distribution_licenses[name] = files
        python_candidates = [
            Path(args.python_license) if args.python_license else Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
            Path(sys.base_prefix) / "LICENSE.txt",
            Path("/usr/share/doc") / f"python{sys.version_info.major}.{sys.version_info.minor}" / "copyright",
            Path("/usr/share/doc") / f"libpython{sys.version_info.major}.{sys.version_info.minor}-stdlib" / "copyright",
        ]
        python_license = next((path for path in python_candidates if path.is_file()), None)
        if python_license is None:
            raise ValueError("Python license unavailable; pass --python-license")
        self.python_license = self.copy(python_license, "python/CPython/LICENSE.txt")
        self.node_license = self.copy(Path(args.node_license), "node/LICENSE")
        common = Path("/usr/share/common-licenses")
        if common.is_dir():
            for path in sorted(common.iterdir()):
                if path.is_file():
                    self.copy(path, "common-licenses/" + path.name)
        if args.input_manifest:
            self._load_deb_inputs(Path(args.input_manifest))

    def copy(self, source, relative):
        source = Path(source).resolve(strict=True)
        destination = self.root / "licenses" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and sha256(destination) != sha256(source):
            raise ValueError(f"conflicting license document: {relative}")
        shutil.copyfile(source, destination)
        return destination.relative_to(self.root).as_posix()

    def _load_deb_inputs(self, path):
        self.deb_root = Path(self.args.php_cgi).resolve().parents[2]
        items = json.loads(path.read_text())
        for item in items:
            archive = path.parent / Path(item["Filename"]).name
            if sha256(archive) != item["SHA256"]:
                raise ValueError(f"Debian input checksum mismatch: {archive.name}")
            control = Parser().parsestr(run(["dpkg-deb", "--field", archive]))
            if control["Package"] != item["Package"] or control["Version"] != item["Version"]:
                raise ValueError("Debian input package/version mismatch")
            source = control.get("Source", control["Package"])
            match = re.fullmatch(r"([^ ]+)(?: \(([^)]+)\))?", source)
            source_name = match.group(1)
            source_version = match.group(2) or control["Version"]
            package = {"package": control["Package"], "version": control["Version"],
                       "source_url": f"https://sources.debian.org/src/{quote(source_name, safe='')}/{quote(source_version, safe='')}/"}
            for line in run(["dpkg-deb", "--contents", archive]).splitlines():
                entry = re.search(r"\s(\./\S+)(?: -> .*)?$", line)
                if entry:
                    self.deb_owners[entry.group(1).removeprefix("./")] = package
        shutil.copyfile(path, self.root / "licenses/debian-inputs.json")

    def _debian_license(self, package):
        name = package["package"].split(":", 1)[0]
        candidates = [path / name / "copyright" for path in self.license_dirs]
        candidates.append(Path("/usr/share/doc") / name / "copyright")
        for path in candidates:
            if path.is_file():
                return {**package, "licenses": [self.copy(path, f"debian/{name}/copyright")]}
        raise ValueError(f"missing copyright document for {name}")

    def for_source(self, source, *, node=False, php=False, pyinstaller=False):
        source = Path(source).resolve(strict=True)
        if source in self.cache:
            return self.cache[source]
        if node:
            record = {"component": "Node.js", "licenses": [self.node_license], "source_url": "https://github.com/nodejs/node"}
        elif pyinstaller:
            record = {"component": "PyInstaller bootloader", "licenses": self.distribution_licenses["pyinstaller"], "source_url": "https://github.com/pyinstaller/pyinstaller"}
        elif self.deb_root and source.is_relative_to(self.deb_root) and source.relative_to(self.deb_root).as_posix() in self.deb_owners:
            record = self._debian_license(self.deb_owners[source.relative_to(self.deb_root).as_posix()])
        elif php and self.args.php_license:
            document = self.copy(Path(self.args.php_license), "php/LICENSE")
            record = {"component": "PHP", "licenses": [document]}
            if self.args.php_source_manifest:
                manifest_path = Path(self.args.php_source_manifest)
                provenance = json.loads(manifest_path.read_text())
                if provenance.get("schema") != "qcs-php-source-v1":
                    raise ValueError("invalid upstream PHP source manifest")
                record.update({"version": provenance["version"],
                               "source_url": provenance["url"],
                               "source_sha256": provenance["sha256"]})
                self.copy(manifest_path, "php/source.json")
                notices = manifest_path.parent / "licenses"
                if notices.is_dir():
                    for notice in sorted(notices.rglob("*")):
                        if notice.is_file():
                            record["licenses"].append(self.copy(notice,
                                "php/components/" + notice.relative_to(notices).as_posix()))
        elif php:
            candidates = []
            for directory in [*self.license_dirs, Path("/usr/share/doc")]:
                candidates.extend(sorted(directory.glob("php*-common/copyright")))
            candidates += [source.parent.parent / "LICENSE", source.parent / "LICENSE"]
            found = next((path for path in candidates if path.is_file()), None)
            if found is None:
                raise ValueError("PHP license unavailable; supply its copyright tree via --license-dir")
            record = {"component": "PHP", "licenses": [self.copy(found, "php/LICENSE")], "source_url": "https://www.php.net/downloads.php"}
        elif source.name.startswith("libpython") or (
            source.is_relative_to(Path(sysconfig.get_path("stdlib"))) and
            "site-packages" not in source.parts and "dist-packages" not in source.parts
        ):
            record = {"component": "CPython", "licenses": [self.python_license], "source_url": "https://www.python.org/downloads/source/"}
        else:
            record = None
            for name in ("cryptography", "cffi", "pycparser"):
                distribution = metadata.distribution(name)
                for entry in distribution.files or ():
                    if Path(distribution.locate_file(entry)).resolve() == source:
                        record = {"component": name, "version": distribution.version,
                                  "licenses": self.distribution_licenses[name]}
                        break
                if record:
                    break
            if record is None:
                candidates = [source]
                if str(source).startswith("/usr/"):
                    candidates.append(Path(str(source)[4:]))
                ownership = None
                for candidate in candidates:
                    result = subprocess.run(["dpkg-query", "-S", str(candidate)], text=True, capture_output=True)
                    for line in result.stdout.splitlines():
                        if ": " in line and not line.startswith("diversion"):
                            ownership = line.split(": ", 1)[0]
                            break
                    if ownership:
                        break
                if not ownership:
                    record = self._supplied_library_license(source)
                    self.cache[source] = record
                    return record
                fields = run(["dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${source:Package}\t${source:Version}", ownership]).split("\t")
                package, version, source_package, source_version = fields
                record = self._debian_license({"package": package, "version": version,
                    "source_url": source_package_url(source_package, source_version)})
        self.cache[source] = record
        return record

    def _supplied_library_license(self, source):
        # Minimal build images can retain copyright trees but strip dpkg's
        # installed-file database. Only explicit --license-dir trees are used.
        stem = source.name.split(".so", 1)[0].lower().replace("_", "-")
        if stem.startswith("libabsl-"):
            stem = "libabsl"
        aliases = {"libz": "zlib1g", "libcrypto": "libssl", "liblber": "libldap",
                   "libbrotlicommon": "libbrotli", "libbrotlidec": "libbrotli",
                   "libbrotlienc": "libbrotli", "libexslt": "libxslt",
                   "libicudata": "libicu", "libicui18n": "libicu",
                   "libicuio": "libicu", "libicuuc": "libicu"}
        stem = aliases.get(stem, stem)
        candidates = []
        for directory in self.license_dirs:
            for package in sorted(directory.iterdir()):
                path = package / "copyright"
                if package.name.lower().startswith(stem) and path.is_file():
                    candidates.append((package.name, path))
        major = re.search(r"\.so\.(\d+)", source.name)
        if major:
            version = major.group(1)
            preferred = {stem + version, stem + "-" + version, stem + version + "t64", stem + "-" + version + "t64"}
            exact = [(package, path) for package, path in candidates if package.lower() in preferred]
            if exact:
                candidates = exact
        if not candidates:
            raise ValueError(f"cannot identify license owner for binary: {source}; supply its copyright directory")
        # Ambiguous package names are acceptable only when their notices agree.
        if len({sha256(path) for _, path in candidates}) != 1:
            raise ValueError(f"ambiguous library copyright mapping: {source.name}")
        package, path = candidates[0]
        record = {"component": package, "licenses": [self.copy(path, f"debian/{package}/copyright")],
                  "provenance": "supplied copyright tree; installed package version not available"}
        match = re.search(r"^Source:\s*(https?://\S+)", path.read_text(errors="replace"), re.MULTILINE)
        if match:
            record["source_url"] = match.group(1)
        return record

    def record(self, destination, source, **flags):
        info = self.for_source(source, **flags)
        relative = destination.relative_to(self.root).as_posix()
        self.records[relative] = {**info, "input_sha256": sha256(source)}


def binary_entries(value):
    if isinstance(value, (tuple, list)):
        if len(value) == 3 and isinstance(value[0], str) and isinstance(value[1], str) and value[2] in ("BINARY", "EXTENSION"):
            yield value
        else:
            for item in value:
                yield from binary_entries(item)


def build(args):
    if platform.system() != "Linux":
        raise ValueError("this builder targets Linux onedir distributions")
    output = Path(args.output).absolute()
    if output.exists() or output.is_symlink():
        raise ValueError("output already exists; choose a new build directory")
    php = Path(args.php_cgi).resolve(strict=True)
    node = Path(args.node).resolve(strict=True)
    extensions = Path(args.php_extensions).resolve(strict=True) if args.php_extensions else None
    for program in (php, node):
        if not program.is_file() or not os.access(program, os.X_OK):
            raise ValueError(f"runtime is not executable: {program}")
    environment = dict(os.environ)
    environment["LD_LIBRARY_PATH"] = ":".join(str(Path(path).resolve(strict=True)) for path in args.library_path)
    php_runtime = probe_runtime(php, environment=environment)
    if args.php_source_manifest:
        source_manifest = json.loads(Path(args.php_source_manifest).read_text())
        if source_manifest.get("version") != php_runtime["version"]:
            raise ValueError("PHP input source manifest version mismatch")
    versions = {"qcs": metadata.version("quantum-content-server"),
                "quantum_leap": metadata.version("quantum-leap-transport"),
                "cryptography": metadata.version("cryptography"),
                "python": platform.python_version(), "pyinstaller": metadata.version("pyinstaller"),
                "php": run([php, "-n", "-v"], env=environment).splitlines()[0],
                "node": run([node, "--version"], env=environment)}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="qcs-build-", dir=output.parent) as temporary:
        temporary = Path(temporary)
        root = temporary / "bundle"
        for directory in ("bin", "lib", "runtimes/php/bin", "runtimes/php/extensions", "runtimes/php/ini-scan", "runtimes/node/bin", "runtimes/lib", "licenses"):
            (root / directory).mkdir(parents=True, exist_ok=True)
        licenses = Licenses(root, args)
        command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--name", "qcs-core",
                   "--distpath", temporary / "frozen", "--workpath", temporary / "work", "--specpath", temporary,
                   "--paths", REPOSITORY,
                   "--paths", Path(importlib.util.find_spec("quantum_leap").origin).parent.parent,
                   "--collect-all", "qcs", "--collect-submodules", "quantum_leap",
                   "--copy-metadata", "quantum-content-server", "--copy-metadata", "quantum-leap-transport",
                   "--copy-metadata", "cryptography", REPOSITORY / "scripts/bundle_entry.py"]
        subprocess.run([str(item) for item in command], cwd=REPOSITORY, check=True)
        shutil.copytree(temporary / "frozen/qcs-core", root / "lib/qcs", symlinks=True)
        licenses.record(root / "lib/qcs/qcs-core", root / "lib/qcs/qcs-core", pyinstaller=True)
        worker = root / "bin/qcs-worker"
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-O2", "-Wall", "-Wextra",
                        "-o", str(worker), str(REPOSITORY / "scripts/native/process_worker.c")], check=True)
        worker.chmod(0o755)
        licenses.records["bin/qcs-worker"] = {
            "component": "Quantum Content Server worker launcher", "licenses": ["LICENSE"],
            "source_url": "https://github.com/WebWalker3D/QLHttp-Server",
            "sha256": sha256(worker),
        }
        analysis = ast.literal_eval((temporary / "work/qcs-core/Analysis-00.toc").read_text())
        for relative, source, kind in binary_entries(analysis):
            destination = root / "lib/qcs/_internal" / relative
            if destination.is_file() and not destination.is_symlink():
                licenses.record(destination, Path(source))
        source_files = [(php, root / "runtimes/php/bin/php-cgi.real", {"php": True}),
                        (node, root / "runtimes/node/bin/node.real", {"node": True})]
        if extensions:
            source_files += [(path.resolve(), root / "runtimes/php/extensions" / path.name, {"php": True}) for path in sorted(extensions.glob("*.so"))]
        # The PyInstaller bootloader itself can require libz before Python
        # starts. Include its closure independently of the selected PHP build.
        dependencies = dict(ldd_dependencies(root / "lib/qcs/qcs-core", environment))
        for source, destination, flags in source_files:
            shutil.copy2(source, destination)
            if flags.get("node"):
                destination.chmod(0o755)
            licenses.record(destination, source, **flags)
            for name, library in ldd_dependencies(source, environment):
                previous = dependencies.get(name)
                if previous and sha256(previous) != sha256(library):
                    raise ValueError(f"conflicting runtime library: {name}")
                dependencies[name] = library
        for name, library in sorted(dependencies.items()):
            destination = root / "runtimes/lib" / name
            shutil.copy2(library, destination)
            licenses.record(destination, library)
        for path in root.rglob("*"):
            if path.is_file() and not path.is_symlink():
                with path.open("rb") as candidate:
                    is_elf = candidate.read(4) == b"\x7fELF"
                if is_elf and path.relative_to(root).as_posix() not in licenses.records:
                    raise ValueError(f"missing binary license inventory: {path.relative_to(root)}")
        enabled = [name for name in PHP_DEFAULT_EXTENSIONS if (root / "runtimes/php/extensions" / (name + ".so")).is_file()]
        ini = "; QCS bundled PHP; per-site -c can replace this file.\nexpose_php=Off\ndisplay_errors=Off\nlog_errors=On\ncgi.force_redirect=1\nallow_url_include=Off\n"
        ini += "disable_functions=exec,passthru,shell_exec,system,proc_open,popen\nsession.save_path=/tmp\n"
        ini += "".join("extension=" + name + ".so\n" for name in enabled)
        (root / "runtimes/php/php.ini").write_text(ini)
        write_launchers(root)
        shutil.copyfile(REPOSITORY / "LICENSE", root / "LICENSE")
        shutil.copyfile(REPOSITORY / "ATTRIBUTION.md", root / "ATTRIBUTION.md")
        shutil.copytree(REPOSITORY / "examples", root / "examples", ignore=shutil.ignore_patterns("*.local.toml", "__pycache__"))
        (root / "licenses/dependencies.json").write_text(json.dumps(licenses.records, indent=2, sort_keys=True) + "\n")
        notes = "QCS runtime bundle\n\nRun bin/qcs --help, bin/qcs verify-bundle, and bin/qcs self-test.\nThis archive includes Python, PHP-CGI and Node; /bin/sh and a compatible Linux/glibc host remain required.\nShared dependencies are inventoried in licenses/dependencies.json. Embedded third-party dependencies require original build provenance for a complete redistribution review.\nThe manifest detects corruption relative to a trusted checksum; it is not a digital signature.\nNo reproducibility, external audit, clean-host or WordPress qualification is asserted by this build.\n"
        (root / "BUNDLE.txt").write_text(notes)
        result = write_manifest(root, {"version": versions["qcs"], "versions": versions,
            "created_utc": datetime.now(timezone.utc).isoformat(), "platform": platform.system().lower() + "-" + platform.machine(),
            "host_abi": {"libc": platform.libc_ver(), "excluded_glibc_libraries": sorted(GLIBC), "shell": "/bin/sh"},
            "php_extensions_enabled": enabled,
            "php_builtin_modules": php_runtime["modules"],
            "php_timezone_database": php_runtime["timezone_database"]})
        verify_bundle(root)
        clean_env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        run([root / "bin/qcs", "--version"], env=clean_env)
        modules = run([root / "runtimes/php/bin/php-cgi", "-m"], env=clean_env)
        missing = set(enabled) - {line.strip().lower() for line in modules.splitlines()}
        if missing:
            raise ValueError("bundled PHP extensions failed to load: " + ", ".join(sorted(missing)))
        run([root / "runtimes/node/bin/node", "--version"], env=clean_env)
        run([root / "bin/qcs", "self-test"], env=clean_env)
        verify_bundle(root)
        root.rename(output)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--php-cgi", required=True)
    parser.add_argument("--node", required=True)
    parser.add_argument("--node-license", required=True)
    parser.add_argument("--python-license")
    parser.add_argument("--php-extensions")
    parser.add_argument("--php-license")
    parser.add_argument("--php-source-manifest")
    parser.add_argument("--library-path", action="append", default=[])
    parser.add_argument("--license-dir", action="append", default=[])
    parser.add_argument("--input-manifest", help="Debian SHA/version manifest next to its .deb inputs")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    try:
        manifest = build(args)
    except (OSError, ValueError, subprocess.SubprocessError, metadata.PackageNotFoundError) as error:
        print(f"bundle build failed: {error}", file=sys.stderr)
        if isinstance(error, subprocess.CalledProcessError):
            print((error.stderr or error.stdout or "")[-4000:], file=sys.stderr)
        return 1
    print(json.dumps({"output": str(Path(args.output).absolute()), "version": manifest["version"],
                      "files": len(manifest["files"]), "manifest_sha256": sha256(Path(args.output) / "manifest.json")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
