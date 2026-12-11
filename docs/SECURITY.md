# Security model and operational boundaries

QCS 0.2.1 is an alpha for explicitly provisioned peers. It has regression coverage and actual encrypted loopback tests; it has not undergone an independent audit or public-hosting qualification.

## Implemented boundaries

- **Transport trust:** pinned, distinct ML-DSA-65 identities; explicit hybrid X25519 + ML-KEM-768 suite 2 by default. Suite 1 requires explicit configuration on both sides. Verification is never disabled to admit a client.
- **Application context:** authority, service, scope and negotiated limits bind the QLH1 association. No host-based proxying, DNS discovery or HTTP fallback is present.
- **Configuration:** strict types/settings, a bounded regular TOML file, private-key permission checks, canonical routes, and credentials/runtimes/Node application outside the static document root.
- **Static files:** no-follow descriptor traversal, nonblocking opens, regular-file checks, hidden/source/secret/backup denial, bounded complete-file reads and post-read metadata checks. A range does not bypass the complete-file cap.
- **Requests:** canonical framing, strict content lengths and bodyless statuses, bounded fields, identity content coding, verified body/END/FIN before dispatch, active-request/buffer limits and absolute deadlines.
- **Responses:** matching request/head hashes, preserved repeated cookies, strict body/metadata contracts, bounded bad-handler errors, explicit receive receipts and bounded drain.
- **Workers:** explicitly configured executable/module; no URL-derived shell command; controlled environment, bounded pipe input/output, wall deadline and process-group cleanup. CGI avoids HTTP_PROXY environment injection. PHP configuration scanning from the host is disabled.
- **Listener:** protocol errors in an association are logged and discarded; a new association can be accepted on the same listener.
- **Bundles:** verification rejects changed, missing or extra files, unsafe symlinks and mode/type differences relative to the manifest. The manifest is an integrity record, not a publisher signature.

## What these controls do not provide

The application worker uses the server's OS identity. It can access what that identity can access and can perform network requests. Process-group cleanup is not a security sandbox against malicious applications that deliberately escape their process group. Use a restricted account, read-only deployment files, explicitly writable data paths and appropriate OS/container confinement.

The CGI/PHP worker applies a 512 MiB address-space limit. Node uses a 128 MiB JavaScript heap setting; its native/external allocations and virtual address reservations are not a total memory limit. Place it under an OS memory limit where required.

The body cap defaults to 8 MiB and cannot exceed the RAW profile's 16 MiB limit. The server's aggregate buffer reservation is an application budget, not a whole-process RSS guarantee: transport queues, parsing and temporary copies also consume memory. Synchronous workers pause transport polling until they return or time out.

A verified request may have committed side effects even if its response is lost. RECEIVED acknowledges a verified response; it is not a transaction commit protocol. Cancellation cannot undo application work. Applications must provide idempotency or transaction semantics where retrying a write matters.

The transport admits one configured peer and one association at a time. Public anonymous admission, multi-client hosting, browser origin/security behavior, independent QLH1 interoperability, external review and WAN/load qualification remain open gates. Do not remove pins or call this alpha a qualified public production web server.

Packaged third-party code retains its own license. Hashes and an ELF dependency inventory do not prove reproducible builds, complete embedded-component provenance or an external redistribution audit; see the runtime packaging document.
