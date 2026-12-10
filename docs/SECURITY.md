# Security model

**Pre-alpha, known-peer experimental implementation. Not independently audited.**

- QCS expects an explicitly provisioned ML-DSA-65 private seed and pinned public peer, used by Quantum Leap's QLS6 authentication. Never turn off pin checks to admit anonymous browsers.
- Site root, identity and peer pin paths are explicitly configured. Place keys **outside** the document root. Restrict file permissions and run as a dedicated unprivileged user.
- The request target is canonical origin-form with no dot-segment traversal, encoded delimiters or arbitrary authority-based forwarding.
- Static file reads reject symlinks and hidden paths and recheck their file identity. Source/config extensions (.php, .cgi, .py, .key, .toml, etc.) aren't served statically.
- Dynamic CGI/PHP-CGI is **opt-in**. Commands are configured, not generated from URLs; children have controlled environment, time budget, bounded output and process limits. This is **not** a complete process sandbox; run inside a container or stronger OS confinement.
- No HTTP listener, automatic TCP/UDP fallback, broad DNS discovery or public peer admission. Only the configured QL service/authority/scope is accepted.
- All request bytes are hash-checked before dispatch to a handler. Transport ACKs are not transaction receipts. Side-effectful requests need app-level idempotency and audit.
- Workers must not access secrets or write to unrelated directories. A full threat model, fuzzing, external audit, public origin security and cross-language conformance are prerequisites to public exposure.

Do not file security details in public issue comments if private reporting is available.
