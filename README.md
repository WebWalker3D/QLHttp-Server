# Quantum Content Server (QCS)

**QLHttp-native, post-quantum website hosting for the [Quantum Leap](https://github.com/WebWalker3D/Quantum-Leap) networking ecosystem.**

[![License: CPAL-1.0](https://img.shields.io/badge/license-CPAL--1.0-blue)](LICENSE)
[![QCS tests](https://github.com/WebWalker3D/QLHttp-Server/actions/workflows/tests.yml/badge.svg)](https://github.com/WebWalker3D/QLHttp-Server/actions/workflows/tests.yml)
![Status: experimental](https://img.shields.io/badge/status-experimental-orange)

**Quantum Content Server** is the official project name; the repository slug remains **QLHttp-Server**.

QCS is a dedicated **Quantum Leap content server**, not a fork of Nginx and not an HTTP-over-TCP listener. Its goal is to serve conventional sites over Quantum Leap's encrypted, authenticated, multiplexed QLS6 transport—eventually from one standalone distribution, with no separately installed Nginx, Apache or PHP-FPM service.

> **Current status: 0.1.0 pre-alpha foundation.** Static resources and a restricted QLH1 server/client implementation are included. CGI and PHP-CGI adapters are opt-in. **PHP itself is not yet bundled**, server-side Node.js is not implemented, QLH1 is not yet an upstream frozen standard, and Feather's ql:// integration is future work. Do not treat this as a public production web server.

## What it does today

| Site technology | Current implementation | Additional work |
|---|---|---|
| HTML, CSS, browser JavaScript | Serves static assets from a configured document root; browser executes JS | Native browser QLHttp support |
| Images, JSON, fonts, SVG, WASM files | Static MIME serving with hashes, ETags and Last-Modified | Streaming/Range for larger assets |
| QLHttp requests | Canonical QLH1 RAW frames over pinned QLS6 sessions | Full QLH1 conformance, Rust client and multiplexed HTTP semantics |
| PHP | Opt-in per-request PHP-CGI integration without PHP-FPM | Bundle PHP interpreter, common extensions and shared libraries |
| CGI, compiled Rust/C apps | Opt-in executable CGI route | Containerized/sandboxed worker pools |
| Python, Perl, Ruby CGI | Explicitly supplied interpreter or executable | Optional runtimes bundled in self-contained packages |
| Server-side JS / Node | Not implemented | Bundled JS engine and compatibility APIs |
| Executable WASM/WASI | Not implemented; .wasm files can be served | Sandboxed WASI runtime |
| Public ql:// sites | Not implemented | Public server identity, discovery, Feather integration |

**Why QLHttp?** QCS delegates cryptographic trust, retransmission, flow control and pacing to [Quantum Leap's QLS6 session engine](https://github.com/WebWalker3D/Quantum-Leap/blob/main/docs/SESSION_V6.md). The site layer handles request routing and actual content generation. There is no accidental HTTP/1.1/2/3 wire compatibility or automatic downgrade.

## Architecture

~~~text
Future Feather ql://       QCS fetch reference client
        |                         |
        +------ QLH1 frames ------+
                     |
            Quantum Leap QLS6
        pinned post-quantum identities
           encryption + streams
                     |
          QUANTUM CONTENT SERVER
              /             \
       static web root     CGI workers
       HTML/CSS/JS/etc     PHP-CGI / binaries
~~~

**Security boundary:** Current QLS6 requires each server to pin exactly one authorized peer, and QCS serves one authenticated association at a time. Public anonymous web clients cannot connect yet. A proper public site-identity and admission model is required, not a shortcut that disables verification.

See [architecture](docs/ARCHITECTURE.md), [security](docs/SECURITY.md), and [development roadmap](docs/ROADMAP.md).

## Quick start: known-peer development

Requires **Linux/POSIX**, **Python 3.11+**, and **Quantum Leap 6.2.0**. Production standalone packaging is future work. From a directory containing two sibling checkouts:

~~~sh
git clone https://github.com/WebWalker3D/Quantum-Leap.git
git clone https://github.com/WebWalker3D/QLHttp-Server.git
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ./Quantum-Leap ./QLHttp-Server
qcs --version
~~~

Create two separate QL identities (example only; keep private seeds private):

~~~sh
mkdir -m 700 QLHttp-Server/identities
quantum-leap keygen --private QLHttp-Server/identities/server.key --public QLHttp-Server/identities/server.pub
quantum-leap keygen --private QLHttp-Server/identities/client.key --public QLHttp-Server/identities/client.pub
quantum-leap fingerprint --public QLHttp-Server/identities/server.pub
quantum-leap fingerprint --public QLHttp-Server/identities/client.pub
~~~

The supplied example configuration uses the server private key and **client** public pin. Copy it before editing:

~~~sh
cd QLHttp-Server
cp examples/qcs.example.toml examples/server.local.toml
qcs check --config examples/server.local.toml
qcs serve --config examples/server.local.toml
~~~

For the client, copy the configuration to *examples/client.local.toml*, swap identity to **client.key** and peer to **server.pub**, and leave authority/service/scope identical. In another shell:

~~~sh
qcs fetch --config examples/client.local.toml --host 127.0.0.1 --path /
~~~

The verified HTML body goes to stdout; status and headers go to stderr. Try the included [example site](examples/site/index.html).

**Limits:** This prototype uses known-length bodies (8 MiB default), RAW QLH1 representation, basic GET/HEAD client methods, strict origin-form paths and an explicitly trusted peer. A common desktop browser cannot speak QLHttp yet.

## PHP without a PHP-FPM service

QCS uses an opt-in CGI adapter that can launch an explicitly selected **PHP-CGI** executable. There is no FastCGI daemon to install or keep running. In development, set the executable path:

~~~toml
[handlers]
php_cgi = "../runtimes/php/bin/php-cgi"
cgi_dir = "/cgi-bin"
~~~

QCS **does not ship the PHP runtime yet**. A final portable distribution must bundle the interpreter, extensions, shared dependencies, licenses and validation on a clean host. If PHP is disabled, .php/.cgi and other sensitive source files are never exposed as static downloads.

CGI workers currently run under the server process's OS identity; use a dedicated restricted user and read-only content root. The current worker is not an independent sandbox. See [security documentation](docs/SECURITY.md).

A typical PHP application may still need a database, specific extensions or external services. “No separately installed web stack” is a packaging goal, not a promise that all third-party application dependencies disappear.

## Development and tests

~~~sh
python -m unittest discover -s tests -v
python -m qcs --version
~~~

GitHub Actions installs a fixed revision of Quantum Leap, tests the pinned QL session loopback, protocol validation, filesystem safety, CGI adapters and Python package. This project intentionally has its **own** CI and release lifecycle.

## Planned

1. Freeze QLH1 conformance with Quantum Leap V6.2.1/V7, including independent Rust/Python interoperability.
2. Complete real-world web semantics: multiple clients, streaming, uploads, range requests, cookies, redirects and state-changing safety.
3. Build a fully self-contained **QCS + bundled PHP** Linux distribution, **without PHP-FPM**.
4. Add optional JavaScript, WASI and language-runtime bundles with isolation and a framework compatibility corpus.
5. Qualify a public site identity model and Feather's ql:// integration before claiming public hosting.

Read the [standalone runtime packaging contract](docs/STANDALONE_RUNTIME.md) for the planned no-extra-installation PHP/JS bundles. Read [ROADMAP.md](docs/ROADMAP.md) for exit criteria and the [QLHttp draft](https://github.com/WebWalker3D/Quantum-Leap/blob/main/docs/QLHTTP_DRAFT.md) for the intended wire protocol.

## License

**Common Public Attribution License Version 1.0 (CPAL-1.0)**—the same license as Quantum Leap, **not MIT**. Original developer: Blaine Bouvier. Read [LICENSE](LICENSE) and [ATTRIBUTION.md](ATTRIBUTION.md).

[Suggested repository About description and GitHub search topics](docs/REPOSITORY_PROFILE.md).
