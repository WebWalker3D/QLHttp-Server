# Quantum Content Server roadmap

## Delivered in 0.2.0 alpha

- Bounded QLH1 RAW requests and responses, body verification, uploads, reusable client sessions, receipts, drain and cancellation controls.
- Current pinned Quantum Leap 6.2.3 dependency and explicit hybrid suite 2 by default.
- Static cache validators/preconditions, correct HEAD handling and single byte ranges.
- PHP-CGI directory indexes, forms, multipart uploads, sessions, cookies, redirects and optional front-controller routing.
- Node application modules with async responses, binary bodies and repeated headers.
- Safe descriptor-based static/CGI access, process cleanup, input/output/deadline limits and completed-body reclamation.
- Strict configuration, generated development identities, recoverable listener errors, installed-runtime diagnostics and integrity-checked Linux bundle builds.

## Remaining acceptance work

| Area | Next concrete gate |
|---|---|
| Public hosting | Upstream QLS6 multi-association listener and public origin/admission model with authenticated server identity; no bypass of pin verification |
| Browser integration | Feather native `ql://` URL, origin, certificate/pin UX, navigation, subresources, cookies and download semantics |
| QLH1 standardization | Freeze the upstream specification and test independent Rust/Python implementations against shared, independently reviewed vectors |
| Larger/streaming content | Negotiate representation streaming and larger limits upstream, including backpressure, cancellation, partial integrity and range behavior |
| Concurrent application execution | Bounded worker pool that keeps transport polling responsive, with cancellation/isolation and application compatibility tests |
| PHP applications | Qualify real framework/WordPress install, login, updates, permalinks and uploads with the explicitly declared database and extension set |
| Node frameworks | Persistent application adapter and lifecycle supervision for Express/Next-style servers, distinct from the per-request module API |
| More runtimes | Explicit Python/Ruby/Perl/WASI bundles with license/provenance inventory and clean-host tests |
| Release qualification | Supported-platform CI artifacts, third-party dependency/source compliance review, external security review, WAN/fault/load tests and operational guidance |

The 0.1 roadmap described several features as planned. Their implemented portions now live together in 0.2.0; version numbers do not imply that every original milestone gate is complete. In particular, an implemented QCS profile cannot freeze an upstream protocol, and a packaged runtime does not establish compatibility with every application or database.
