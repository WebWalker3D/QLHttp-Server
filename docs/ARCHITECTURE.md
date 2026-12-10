# Architecture — QLHttp is the network boundary

Quantum Content Server is its own site application, not a fork of Nginx. Network delivery comes from the public QLS6 interface in Quantum Leap. QCS does not reimplement post-quantum key exchange, signatures, AEAD, replay protection, congestion control or retransmission.

## 0.1.0: restricted first implementation

The [QLHttp draft](https://github.com/WebWalker3D/Quantum-Leap/blob/main/docs/QLHTTP_DRAFT.md) proposes wire profile **QLH1**. QCS 0.1 implements a **RAW-only subset** over a pinned QLS6 session: one app-scope HELLO/WELCOME, interactive control stream ID 1, odd client request streams, canonical known-length request/response HEAD, END and FIN, and BODY_READY for non-empty bodies. QLH1 is still a draft and this code is not an independently qualified implementation.

The server uses the current QLS6 accept() API: one authorized client pin and one transport socket lease. It serially serves associations and handles multiple request streams per association up to the explicit session limits, but this is **not** a multi-peer public listener. All site context (authority, deployment-service label, 32-byte scope ID, resource caps) is configured by the operator and verified at setup. Client-supplied authorities are not destinations.

The static layer opens the document root with directory-file descriptors and O_NOFOLLOW, checks regular file identity before/after reading and blocks hidden names, symlink traversal, and script/source extensions in the static path. If a handler fails, script sources are not served.

## Dynamic application adapters

CGI and PHP-CGI are separate from the QL transport. The optional adapter maps a verified QLHttp request to selected CGI environment variables, sends a bounded complete body over stdin, and checks bounded output headers and body. It does not install PHP-FPM or run a shell with untrusted arguments.

A PHP-CGI executable still needs to exist. To satisfy the eventual zero-extra-installation goal, QCS releases must package a tested PHP interpreter and extensions *inside* the distribution with all license notices. A PHP site needing MySQL, Redis, proprietary extensions, etc. will still need those separately unless bundled and configured.

The worker's resource limits are not equivalent to OS-level sandboxing. Run it under a dedicated unprivileged account, use container/namespace isolation, and implement per-route policies before exposing untrusted dynamic code.

## Production readiness blockers

- Public website identity and anonymous visitor admission without disabling QLS6 peer authentication.
- Multiple concurrent peers and services, connection rotation, request lifecycle and denial-of-service protection.
- Full QLH1 conformance including cancel, errors, RECEIVED, idempotency, QSH6, streaming and budgets.
- Large assets, range delivery, multipart forms/uploads, WebSocket/SSE, cookies, redirects and HTTP-origin policy.
- Sandboxed runtimes, PHP extension inventory, packaged server-side JS, WASI and optional CGI interpreters.
- Cross-language Rust/Python vectors and independent cryptographic / protocol security audit.
- Feather ql:// URL/origin handling and optionally authenticated name discovery.

A real QLH1 HTTP gateway would be a *different, explicit* application service; QCS does not expose one by default.
