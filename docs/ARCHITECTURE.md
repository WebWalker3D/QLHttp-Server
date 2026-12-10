# Architecture

QCS is the content layer above Quantum Leap's QLS6 authenticated session engine. It uses QLH1 application framing and does not implement its own key exchange, congestion controller or retransmission protocol.

```mermaid
flowchart TD
    Client["qcs client"] --> Session["Pinned QLS6 association"]
    Session --> Exchange["QLH1 validation and verified bodies"]
    Exchange --> Routes["QCS routing"]
    Routes --> Static["Static files"]
    Routes --> PHP["PHP-CGI or CGI worker"]
    Routes --> Node["Node application module"]
```

## Trust and session ownership

Each configuration supplies a private ML-DSA-65 seed, a distinct peer public pin, authority, service, scope and matching application limits. The CLI passes an explicit crypto suite to both `connect` and `accept`; suite 2 combines X25519 and ML-KEM-768. There is no automatic suite downgrade.

The upstream session object leases its socket and has a single owner. QCS therefore accepts one association from its configured peer at a time, then returns to accepting. Several request streams can be active within that association. This is not a public multi-client listener. A malformed association does not terminate the accept loop.

## Request lifecycle

HELLO/WELCOME binds the application context and limits. A request head declares a known body length and hash; the server sends BODY_READY before accepting a nonempty body. Canonical DATA segmentation, END and stream completion must all verify before dispatch. Deadlines cover incomplete heads and slow uploads. Active-request and aggregate buffer reservations prevent a collection of accepted bodies from growing without bound.

Static reads use descriptor-relative, no-follow, nonblocking traversal and require regular files. The selected index is checked against source/secret policies. Dynamic execution inherits the validated script descriptor instead of reopening its pathname.

A response head binds to its request. The client validates declared length, headers, body hash, END and stream completion, then emits a RECEIVED control message. Completed request/response bodies are released while compact correlation state remains for session controls. At its request limit the server sends DRAIN and flushes outstanding transport data to its bounded deadline.

See [QLH1_PROFILE.md](QLH1_PROFILE.md) for exact control support and representation restrictions.

## Applications

PHP and executable CGI run in fresh subprocesses with controlled environment, inherited script descriptor, bounded pipes, CPU/address-space/file-descriptor limits and an absolute timeout. The worker group is terminated on success as well as failure, so a script cannot leave ordinary descendants running. PHP uses CGI SAPI directly; no PHP-FPM daemon is involved.

Node also runs once per request. It imports a configured module outside the web root, passes request metadata and a Buffer body, and serializes a bounded response. JavaScript heap size, pipe bytes and wall time are bounded. Node's V8 address-space reservations prevent applying the PHP process address-space limit; use OS isolation for a total process-memory bound.

Handlers are synchronous. The server can verify multiple upload streams, but application callbacks run one at a time and temporarily pause transport polling. Cancellation processed after an application's dispatch cannot roll back its writes. A worker pool requires a separate lifecycle/isolation design.

## Distribution

The source package pins Quantum Leap to an immutable revision. The portable builder freezes the Python application and copies explicit PHP/Node executables, PHP extensions, discovered shared-library dependencies and available third-party license/provenance records. The bundle locates itself independently of the current directory and runs through dedicated launchers. Every packaged entry is included in a SHA-256/type/mode manifest.

See [STANDALONE_RUNTIME.md](STANDALONE_RUNTIME.md) for build inputs, platform assumptions and verification limits.
