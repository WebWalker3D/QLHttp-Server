# Self-contained runtime distribution — proposed release contract

The end-user requirement is **one installable Quantum Content Server bundle** with the languages the distribution promises. An HTTP-to-QL bridge or an instruction to install php-fpm is not acceptable as the finished experience.

## Distribution structure

~~~text
quantum-content-server-X.Y.Z-linux-x86_64/
  bin/qcs                    # native/standalone launcher (planned)
  lib/quantum-leap/          # pinned QLS6 and QLH1 implementation
  runtimes/php/bin/php-cgi   # official PHP CGI SAPI; no separate php-fpm
  runtimes/php/lib/          # only required PHP modules and linked libraries
  runtimes/php/php.ini       # controlled ini, per-site overrides restricted
  runtimes/javascript/      # optional supported JS runtime
  runtimes/wasm/            # optional WASI engine
  licenses/                 # CPAL, PHP and third-party notices
  examples/
  manifest.json             # version, SHA-256, build toolchains, dependency tree
~~~

This is a **design**, not an archive already produced by the 0.1.0 foundation.

The initial runtime target is Linux x86_64. Every binary release must be built reproducibly, smoke-tested in a clean minimal container that lacks Nginx/Apache, system PHP, php-fpm and Node, and verified by SHA-256 manifest. A user must be able to unpack, configure an identity, select a document root and start serving *without a separate application-server package installation*.

## PHP processing

Use upstream PHP's **CGI SAPI** as a process worker initially. This avoids FastCGI/PHP-FPM setup while preserving standard PHP superglobals and response headers. A persistent embedded SAPI or worker pool may be considered after benchmarking and isolation.

Required functions: GET/HEAD/POST, URL-encoded form handling, multipart uploads, response status and headers, sessions, redirects, cookies, include/require, OPcache (where effective), content type, environment and error handling. Bundle an explicit tested extension set: mbstring, XML, curl, OpenSSL, PDO, PDO_MySQL, MySQLi, GD, ZIP, fileinfo and intl, subject to distributable builds and license review.

Use a controlled per-site php.ini and allowlist application capabilities. Defaults must deny reads outside the site and explicit data/config mounts and avoid arbitrary subprocess launching. Libraries and extensions must be loaded from the bundle, not silently from the host.

For a WordPress-style qualification fixture, bring up its **database as a separately declared service**, never hide the dependency. Test install, login, uploads, forms, routing, cookies and multiple request sequences, not just printing PHP_VERSION.

## Server-side JavaScript and compiled apps

Browser JavaScript is a static asset and executes in Feather, not QCS. Server-side JS requires a distinct optional bundled engine. Decide between a minimal non-Node-compatible interpreter and a heavier Node-compatible runtime by measuring actual framework requirements, not by calling any JS interpreter “Node support.”

Rust/C/C++ applications may run as explicitly configured compiled CGI handlers or future native/WASM plugins. Python/Ruby/Perl require corresponding optional interpreters and runtime libraries. A modular distribution can remain lean by shipping a core + selected runtime bundles, while a full-fat distribution contains common runtimes without extra installation.

## Acceptance gates before advertising turnkey support

1. Unpack a signed or hash-verified artifact onto a clean supported host with no external web/runtime packages.
2. Start QCS with an existing, explicitly trusted QL identity.
3. Serve HTML, CSS, browser JS, JSON, static media; validate MIME/cache/range behavior.
4. Execute PHP forms, cookies, sessions, redirects, database requests and uploads **with bundled PHP alone**; confirm no PHP-FPM service/socket exists.
5. Run a bounded CGI executable and, if included, JS and WASM application fixtures under a restricted OS identity.
6. Verify bounded concurrency, slow-client pressure, cancellation/restart and no symlink traversal or secret disclosure.
7. Pass independent Rust/Python QLH1 conformance, external review and real WAN tests before public deployment.

See [ROADMAP.md](ROADMAP.md) for milestones and [SECURITY.md](SECURITY.md) for current worker isolation limits.
