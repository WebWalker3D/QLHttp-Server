# Quantum Content Server (QCS)

**Website hosting over [Quantum Leap](https://github.com/WebWalker3D/Quantum-Leap), with static files, PHP, CGI and server-side JavaScript.**

[![License: CPAL-1.0](https://img.shields.io/badge/license-CPAL--1.0-blue)](LICENSE)
[![QCS tests](https://github.com/WebWalker3D/QLHttp-Server/actions/workflows/tests.yml/badge.svg)](https://github.com/WebWalker3D/QLHttp-Server/actions/workflows/tests.yml)
![Status: alpha](https://img.shields.io/badge/status-0.2.1%20alpha-orange)

**Quantum Content Server** is the project name; **QLHttp-Server** is the repository name. QCS serves QLH1 application messages over authenticated QLS6 sessions. Quantum Leap provides encrypted transport, retransmission and stream flow control; QCS supplies routing, file serving and application execution.

> **Current status: 0.2.1 alpha, for explicitly trusted peers.** QCS includes verified request uploads, reusable client sessions, bounded exchanges, static caching and byte ranges, PHP-CGI/CGI execution, and a Node application handler. The Linux bundle builder packages QCS, Python, Quantum Leap, PHP-CGI, Node, selected PHP extensions and their shared libraries together. Public-client admission and Feather's native `ql://` support remain external integration work. QLH1 is an upstream draft; this release implements the documented [QCS RAW profile](docs/QLH1_PROFILE.md). Public production hosting has not been qualified.

## What works

| Capability | Implementation in 0.2.1 | Boundary |
|---|---|---|
| HTML, CSS, browser JavaScript, images, fonts, WASM assets | Static serving with MIME types, SHA-256 ETags, Last-Modified, conditional requests and single byte ranges | Entire selected file must fit the configured body cap |
| PHP sites | PHP-CGI without PHP-FPM; forms, multipart bodies, cookies, sessions, redirects, directory indexes and optional front-controller fallback | Applications still need their required extensions, database and other services |
| Server-side JavaScript | Real Node process executing an explicit async application module; binary responses and repeated cookies | Fresh process per request; persistent Express/Next servers need a separate adapter |
| CGI and compiled Rust/C applications | Explicit CGI directory; bounded input/output and execution time | Interpreter-based CGI needs its interpreter; workers use the server's OS identity |
| QLHttp requests | GET, HEAD, POST, PUT, PATCH, DELETE and OPTIONS through the reference client; verified bodies and ordered headers | RAW, known-length representations; no WebSocket/SSE or unbounded streaming |
| Session reliability | Reusable client; exchange receipts, drain and cancellation handling; deadlines and buffer/active-request limits | One pinned peer and one authenticated association at a time |
| Cryptography | Explicit **X25519 + ML-KEM-768 suite 2** using pinned Quantum Leap 6.2.4 and ML-DSA-65 identities | Legacy suite 1 is an explicit configuration choice; no automatic downgrade |
| Standalone Linux packaging | Frozen Python application plus PHP/Node executables, library closure, notices and SHA-256 manifest | Build and qualify for the target Linux/glibc platform; source installation is a separate option |

A normal browser cannot open QCS yet. Use `qcs fetch` or the Python client until Feather supplies a native QLH1 integration. QCS does not expose an HTTP-over-TCP listener or silently downgrade to HTTP.

## Quick start

### Source installation

Requires Linux, Python 3.11+ and Git during installation. The package declares an immutable Quantum Leap dependency; a separate sibling checkout is no longer required.

```sh
git clone https://github.com/WebWalker3D/QLHttp-Server.git
cd QLHttp-Server
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
qcs --version
qcs self-test
```

Create a working local site, two distinct ML-DSA identities, and paired server/client configuration files:

```sh
qcs init --directory ../qcs-site
qcs check --config ../qcs-site/server.toml
qcs serve --config ../qcs-site/server.toml
```

In another terminal using the same environment:

```sh
qcs fetch --config ../qcs-site/client.toml --host 127.0.0.1 --path /
```

`qcs init` creates a private project directory and owner-only private keys. It refuses to overwrite an existing directory. The two configurations share the same authority, application service, scope and limits, with opposite identity/pin roles. Keep private keys outside the document root.

### Virtual hosts

One QCS listener can serve several named sites with separate document roots,
QLH1 profiles and application handlers. See the [virtual hosting guide](docs/VIRTUAL_HOSTS.md)
for server and client configuration.

### Portable distribution

The [bundle build instructions](docs/STANDALONE_RUNTIME.md) produce an unpackable Linux directory. Its `bin/qcs` uses packaged Python, Quantum Leap, PHP-CGI and Node; the target machine does not need separately installed application runtimes or a PHP-FPM service.

```sh
./bin/qcs verify-bundle
./bin/qcs self-test
./bin/qcs init --directory ../my-site
./bin/qcs serve --config ../my-site/server.toml
```

When run from a bundle, `init` configures its PHP runtime automatically. Configure a Node application and route explicitly. The integrity manifest detects changes relative to that manifest; an independently trusted archive checksum or signature is needed to authenticate the publisher.

## Requests, uploads and caching

The response body is verified before it is written to stdout or a new `--output` file. Status and headers go to stderr as JSON. Headers remain an ordered list so multiple `Set-Cookie` values are preserved.

```sh
# Metadata only
qcs fetch --config ../qcs-site/client.toml --host 127.0.0.1 --path / --head

# Single byte range
qcs fetch --config ../qcs-site/client.toml --host 127.0.0.1 \
  --path /image.png --header 'range: bytes=0-1023' --output image-prefix.bin

# A form submission; --data defaults the method to POST
qcs fetch --config ../qcs-site/client.toml --host 127.0.0.1 \
  --path /hello.php --header 'content-type: application/x-www-form-urlencoded' \
  --data 'name=Blaine'

# An explicit method and bounded file upload
qcs fetch --config ../qcs-site/client.toml --host 127.0.0.1 \
  --path /api/upload --method PUT --data-file payload.bin
```

The default body cap is **8 MiB**, configurable up to **16 MiB**. Range requests currently select from a file within that cap; they do not bypass it. Request bodies must be fully verified before an application runs. Application-level idempotency is still necessary when retrying a state-changing operation after a lost response.

## PHP, Node and CGI configuration

Paths in TOML are relative to the configuration file. Runtime binaries, PHP configuration and the Node application must be outside the static document root.

```toml
[handlers]
php_cgi = "../qcs-bundle/runtimes/php/bin/php-cgi"
php_ini = "../qcs-bundle/runtimes/php/php.ini"
# php_front_controller = "/index.php"
# cgi_dir = "/cgi-bin"
node = "../qcs-bundle/runtimes/node/bin/node"
node_app = "app.mjs"
node_route = "/api"
timeout_seconds = 5
```

A Node application exports a function:

```js
export default async function handler(request) {
  return {
    status: 200,
    headers: [["content-type", "application/json"]],
    body: JSON.stringify({ method: request.method, path: request.path })
  };
}
```

PHP can serve `/index.php` and directory indexes, with missing-path fallback enabled by `php_front_controller`. The adapter preserves the original URL and query for application routing. It loads only the explicit PHP configuration; ambient host `php.ini` scanning is disabled.

See [application configuration and examples](docs/APPLICATIONS.md) for PHP, Node, CGI, extension and routing details. A MySQL-compatible database is **not included**. PHP compatibility alone is not a WordPress deployment qualification.

## Reliability and safety

The 0.2.0 overhaul fixes source disclosure through directory indexes and backups, blocking FIFO opens, stale cache comparisons, incorrect HEAD responses, lost/reordered cookies, CGI redirect handling, leaked worker descendants, unbounded retained exchange bodies, ignored active-request limits, and final-response truncation during session shutdown.

QCS rejects hidden paths, symlinks, protected source/config files, malformed protocol metadata, oversized bodies and noncanonical framing. A rejected authenticated session is logged and the listener accepts the next session. Completed body buffers are released instead of accumulating for the session's lifetime.

These controls do not constitute a process sandbox. Applications run under the server's OS identity. Deploy with an appropriate restricted account or container. Network cancellation cannot undo application side effects, and a running synchronous handler completes or reaches its worker timeout before the server can process another event.

Read [security boundaries](docs/SECURITY.md), [architecture](docs/ARCHITECTURE.md), and the [remaining roadmap](docs/ROADMAP.md).

## Development and verification

```sh
python -m unittest discover -s tests -v
qcs self-test --php-cgi /path/to/php-cgi --node /path/to/node
python -m build
```

Set `QCS_PHP_CGI` when running the tests to execute real PHP integration fixtures. Node tests use the available `node` executable. CI runs Python 3.11–3.13, tests real PHP-CGI and Node, verifies hybrid QLS6 loopback, builds the Python package, and compiles pinned upstream PHP with embedded timezone data for the portable distribution. It smoke-tests that distribution in a clean OS container.

The regression suite covers static and dynamic content, configuration/file boundaries, protocol framing, flow limits, memory release, timeout/cancel/drain behavior, real PHP forms/uploads/sessions/timezones, real Node handlers, and bundle integrity. The operator `self-test` verifies static, HEAD, ranges, caching and selected runtimes across actual encrypted loopback sessions.

## License and attribution

QCS remains under the **Common Public Attribution License Version 1.0 (CPAL-1.0)**. Original developer: **Blaine Bouvier**. See [LICENSE](LICENSE) and [ATTRIBUTION.md](ATTRIBUTION.md). Packaged third-party runtimes and libraries retain their own licenses; their inclusion does not relicense them under CPAL.

[Repository description and topics](docs/REPOSITORY_PROFILE.md).
