# Quantum Content Server milestones

| Milestone | What must work | Status |
|---|---|---|
| **0.1 foundation** | CPAL project, QLH1 reference frames, QLS6 pinned-peer loopback, static site, opt-in CGI/PHP-CGI, regression tests and docs. | Implemented as pre-alpha |
| **0.2 QLHttp contract** | Canonical QLH1 conformance including receipts, cancellation, bounded QSH6, independent Rust/Python fixtures and verified interop against Quantum Leap. | Planned |
| **0.3 website semantics** | Multi-client listener, normal forms/cookies/redirects, streaming, range requests, uploads, quotas and app error behavior. | Planned |
| **0.4 bundled PHP** | Reproducible stand-alone Linux package containing PHP-CGI plus common extensions and third-party licenses. Validate PHP frameworks without PHP-FPM installation. | Planned |
| **0.5 app runtimes** | Optional bundled JS and WASI runtimes, CGI process pools, reliable logging, metrics, secure admin controls. | Planned |
| **1.0 qualification** | Public site identity model, Feather ql://, real WAN tests, external audit, production documentation. | Not started |

Maintain two separate truths: **the HTTP-like protocol is a QLHttp design**, while **PHP/CGI/etc are site execution technologies**. The first cannot make every interpreter appear automatically, and a bundled interpreter cannot make an arbitrary site independent of its database or custom extensions.

Build the smallest verifiable deployment first; don't copy Nginx internals merely to claim a fork.
