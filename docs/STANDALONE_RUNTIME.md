# Portable QCS runtime distribution

QCS 0.2.0 includes an executable Linux bundle builder. It freezes QCS and Python with PyInstaller and packages explicitly supplied PHP-CGI, Node, selected PHP extensions and their ELF shared-library dependencies. The target machine does not need a Python/PHP/Node installation, Nginx, Apache or PHP-FPM.

This is a Linux/glibc distribution, not a universal static binary. It still requires the target operating system's compatible glibc, ELF loader and `/bin/sh`. The CI target is **Ubuntu 24.04 x86_64**. A bundle built on a newer platform must not be advertised as supporting older glibc hosts without testing there.

## Layout

| Path | Purpose |
|---|---|
| `bin/qcs` | Relocatable launcher |
| `lib/qcs/` | Frozen application, Python and imported Python dependencies |
| `runtimes/php/bin/php-cgi` | Relocatable PHP launcher with explicit ini and extension directory |
| `runtimes/php/extensions/` | Supplied PHP extension modules |
| `runtimes/php/php.ini` | Controlled default configuration |
| `runtimes/node/bin/node` | Relocatable Node launcher |
| `runtimes/lib/` | Required shared libraries, excluding the host glibc family |
| `licenses/` | Upstream notices and binary dependency/source records |
| `examples/` | Example configuration/site/application |
| `manifest.json` | Version, runtime versions, ABI information, extensions and every packaged file's metadata/hash |

Keep your site, keys, writable data and configuration **outside this directory**. Adding files inside a sealed distribution deliberately causes verification to fail.

## Build

Build on the oldest Linux/glibc platform you intend to support. Supply trusted executables: the builder runs their version probes and `ldd`; it is not a sandbox for an arbitrary downloaded binary.

A typical Ubuntu 24.04 builder installs Python development/venv packages, PHP 8.3 CGI and the desired extension packages. These are builder inputs; they are not required packages on the target host. Use Node 24.22.3 with its exact upstream LICENSE document.

```sh
python -m pip install . 'pyinstaller==6.19.0' 'pyinstaller-hooks-contrib==2026.11'
python scripts/build_bundle.py \
  --php-cgi /usr/bin/php-cgi8.3 \
  --php-extensions /usr/lib/php/20230831 \
  --node /path/to/node-v24.22.3/bin/node \
  --node-license /path/to/node-v24.22.3/LICENSE \
  --license-dir /usr/share/doc \
  --output dist/quantum-content-server-0.2.0-linux-x86_64
```

The output must not exist. For runtimes extracted outside the host filesystem, supply `--library-path` for their dependency directory and `--license-dir` for their copyright tree. `--input-manifest` can record verified Debian archive names, versions and SHA-256 values; the referenced `.deb` files must be beside it. See `--help` for the complete input interface.

The builder fails if a required shared library or a binary's license mapping is missing. It records hashes of inputs and package/source information where available. Where a stripped build image supplies copyright files but no package database, it records that provenance limitation explicitly instead of inventing package versions.

## Run and verify

```sh
./bin/qcs verify-bundle
./bin/qcs self-test
./bin/qcs init --directory ../my-site
./bin/qcs check --config ../my-site/server.toml
./bin/qcs serve --config ../my-site/server.toml
```

`self-test` uses a real suite-2 encrypted QLS6 loopback association for static GET, HEAD, ranges, conditional caching, PHP form/cookie handling and Node application execution. It uses the bundled runtimes automatically. `init` enables bundled PHP in the server configuration; a Node module/route remains explicit.

The manifest rejects changed, missing or added files, changed modes, nonregular entries, duplicate paths and symlink escapes. Its purpose is integrity relative to a trusted manifest. It cannot authenticate itself if an attacker replaces both a file and the manifest; verify a publisher-provided archive hash/signature through a trusted channel.

CI relocates the output to a path containing spaces, mounts it read-only in `ubuntu:24.04` with networking disabled, verifies that Python/PHP/Node and common web-server commands are absent, then runs verification, encrypted runtime diagnostics, initialization and config validation. This is a deployment smoke test, not a WAN, performance or application compatibility benchmark.

## PHP extension and application contract

When present in the supplied extension directory, the default ini enables PDO, MySQLnd, MySQLi/PDO_MySQL, mbstring, XML/DOM/SimpleXML/XMLReader/XMLWriter/XSL, curl, GD, intl, ZIP, SQLite/PDO_SQLite, fileinfo, ctype, iconv, exif, phar and tokenizer. The exact enabled list is in `manifest.json`. Extensions are loaded in dependency order. OPcache is not promised to improve fresh CGI processes.

The bundled ini suppresses error disclosure, disables `allow_url_include` and common subprocess functions, and uses temporary storage for sessions. Operators can supply a per-site `php_ini` outside the web root for explicit data/session paths and required capabilities. These settings are not a sandbox. See [SECURITY.md](SECURITY.md).

PHP forms, multipart parsing, includes, sessions, redirects and repeated cookies have real interpreter fixtures. **A database server is not bundled.** MySQL drivers provide client connectivity; they do not make WordPress independent of a MySQL-compatible server. A full WordPress install/login/update/upload qualification remains an acceptance gate.

## Node contract

Node is included as a real runtime. QCS calls a configured application module once per request; it does not start an arbitrary persistent Express/Next TCP server. The worker supports asynchronous handlers, WHATWG Responses, binary bodies and ordered repeated cookies, with bounded response collection and an execution deadline. See [APPLICATIONS.md](APPLICATIONS.md).

## Release provenance and limits

QCS and Quantum Leap remain CPAL-1.0. PHP, Node, Python, cryptography, PyInstaller and copied libraries retain their original licenses and notices. `licenses/dependencies.json` maps copied binaries to the available notices and source provenance. Embedded third-party code cannot be discovered completely through `ldd`; original runtime build records and their notices remain necessary for a complete redistribution review.

The builder does not claim bit-for-bit reproducibility, a complete external license audit, an external security audit or public-hosting readiness. Record the actual build inputs and clean-host test results before publishing a platform artifact. GitHub Actions outputs are candidate build artifacts; creating a tagged release is a separate publication step.
