# Portable QCS runtime distribution

QCS 0.2.1 includes an executable Linux bundle builder. It freezes QCS and Python with PyInstaller and packages explicitly supplied PHP-CGI, Node, selected PHP extensions and their ELF shared-library dependencies. The target machine does not need a Python/PHP/Node installation, Nginx, Apache or PHP-FPM.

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

The CI build compiles the pinned upstream PHP 8.4.27 source with its embedded timezone database and common extensions built in. Distribution-patched PHP builds can depend on a fixed `/usr/share/zoneinfo` path and crash on a clean host; the bundle builder rejects a system timezone database instead of relying on that host data.

Install Python development/venv tools and the C/C++ library development packages listed in `.github/workflows/tests.yml` on the builder. These are build inputs, not target-host requirements. Use Node 24.22.3 with its exact upstream LICENSE document.

```sh
python -m pip install . 'pyinstaller==6.19.0' 'pyinstaller-hooks-contrib==2026.11'
python scripts/build_php.py \
  --version 8.4.27 \
  --sha256 dcf93923b0e38e0d5252b25b796520b5a47761a08b3488b6d0b5d1115764d3f0 \
  --jobs 2 --output /tmp/qcs-php
python scripts/build_bundle.py \
  --php-cgi /tmp/qcs-php/bin/php-cgi \
  --php-license /tmp/qcs-php/LICENSE \
  --php-source-manifest /tmp/qcs-php/source.json \
  --node /path/to/node-v24.22.3/bin/node \
  --node-license /path/to/node-v24.22.3/LICENSE \
  --license-dir /usr/share/doc \
  --output dist/quantum-content-server-0.2.1-linux-x86_64
```

The outputs must not exist. The PHP archive hash is pinned to [the official release record](https://www.php.net/releases/index.php?json&version=8.4.27); the source builder records its URL, hash, configure flags and PHP license/embedded-component notices. For runtimes extracted outside the host filesystem, supply `--library-path` for their dependency directory and `--license-dir` for their copyright tree. `--input-manifest` can record verified Debian archive names, versions and SHA-256 values; the referenced `.deb` files must be beside it. See `--help` for the complete input interface.

The builder fails if a required shared library or a binary's license mapping is missing. It records hashes of inputs and package/source information where available. Where a stripped build image supplies copyright files but no package database, it records that provenance limitation explicitly instead of inventing package versions.

## Run and verify

```sh
./bin/qcs verify-bundle
./bin/qcs self-test
./bin/qcs init --directory ../my-site
./bin/qcs check --config ../my-site/server.toml
./bin/qcs serve --config ../my-site/server.toml
```

`self-test` uses a real suite-2 encrypted QLS6 loopback association for static GET, HEAD, ranges, conditional caching, PHP form/cookie/timezone handling and Node application execution. It uses the bundled runtimes automatically. `init` enables bundled PHP in the server configuration; a Node module/route remains explicit.

The manifest rejects changed, missing or added files, changed modes, nonregular entries, duplicate paths and symlink escapes. Its purpose is integrity relative to a trusted manifest. It cannot authenticate itself if an attacker replaces both a file and the manifest; verify a publisher-provided archive hash/signature through a trusted channel.

CI relocates the output to a path containing spaces, mounts it read-only in `ubuntu:24.04` with networking disabled, verifies that Python/PHP/Node and common web-server commands are absent, then runs verification, encrypted runtime diagnostics, initialization and config validation. This is a deployment smoke test, not a WAN, performance or application compatibility benchmark.

## PHP extension and application contract

The upstream PHP build includes the common extensions directly in the executable. For optional dynamically supplied modules, the default ini enables PDO, MySQLnd, MySQLi/PDO_MySQL, mbstring, XML/DOM/SimpleXML/XMLReader/XMLWriter/XSL, curl, GD, intl, ZIP, SQLite/PDO_SQLite, fileinfo, ctype, iconv, exif, phar and tokenizer. The actual loaded module list and dynamically enabled extension list are in `manifest.json`. Dynamic modules are loaded in dependency order. OPcache is not promised to improve fresh CGI processes.

The bundled ini suppresses error disclosure, disables `allow_url_include` and common subprocess functions, and uses temporary storage for sessions. Operators can supply a per-site `php_ini` outside the web root for explicit data/session paths and required capabilities. These settings are not a sandbox. See [SECURITY.md](SECURITY.md).

PHP forms, multipart parsing, includes, sessions, redirects and repeated cookies have real interpreter fixtures. **A database server is not bundled.** MySQL drivers provide client connectivity; they do not make WordPress independent of a MySQL-compatible server. The [WordPress acceptance run](../benchmark/release-qualification/README.md) covers installation, login, multipart media, a core update, and database migration through encrypted QCS requests.

## Node contract

Node is included as a real runtime. QCS calls a configured application module once per request; it does not start an arbitrary persistent Express/Next TCP server. The worker supports asynchronous handlers, WHATWG Responses, binary bodies and ordered repeated cookies, with bounded response collection and an execution deadline. See [APPLICATIONS.md](APPLICATIONS.md).

## Release provenance and limits

QCS and Quantum Leap remain CPAL-1.0. PHP, Node, Python, cryptography, PyInstaller and copied libraries retain their original licenses and notices. `licenses/dependencies.json` maps copied binaries to the available notices and source provenance. Embedded third-party code cannot be discovered completely through `ldd`; original runtime build records and their notices remain necessary for a complete redistribution review.

The builder does not claim bit-for-bit reproducibility, a complete external license audit, an external security audit or public-hosting readiness. Record the actual build inputs and clean-host test results before publishing a platform artifact. GitHub Actions outputs are candidate build artifacts; creating a tagged release is a separate publication step.
