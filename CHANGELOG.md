# Changelog

## 0.2.1

- Pin Quantum Leap 6.2.4 with QLS6 bulk scheduling and short-deadline handshake recovery.
- Refill QLH1 responses in bounded batches and reduce reusable receipt latency.
- Use a native worker launcher with existing limits and preserve Node executable mode.
- Resolve ICU and EXSLT notices when rebuilding a portable bundle from supplied Ubuntu libraries.

## 0.2.0 — alpha overhaul

### Added

- Current immutable Quantum Leap 6.2.3 dependency, explicit hybrid suite 2 default and no implicit downgrade.
- Reusable QLH1 client, verified request bodies, request headers/methods, receive receipts, drain and correlated cancellation handling.
- Active-request, aggregate buffer and absolute deadline enforcement; bounded final-response flush.
- Conditional cache preconditions, weak/list/wildcard ETag matching, single byte ranges and If-Range.
- PHP directory indexes, optional front-controller routing, real form/upload/session fixtures and explicit PHP configuration.
- Real per-request Node application modules with async and binary responses, ordered cookies and bounded stream accumulation.
- Portable Linux builder containing Python/QCS/QL/PHP/Node, selected PHP extensions, library and license inventories, relocatable launchers and integrity manifest verification.
- `qcs init`, stronger `check`, `self-test`, `verify-bundle`, and file/body/header options for `fetch`.

### Fixed

- Dynamic source disclosure through configured indexes, protected-source backups and database sidecars.
- Blocking FIFO/device opens and script validation/execution pathname races.
- HEAD error bodies, lost representation lengths, duplicate-cookie loss/reordering and stale Last-Modified comparisons.
- CGI Location status, missing-script status, malformed worker headers, unsafe environment forwarding, worker timeout status and lingering ordinary descendants.
- Node CommonJS handler selection and per-chunk memory amplification.
- Frozen-worker startup after environment sanitization, process-cleanup test races, and PHP dependence on missing host timezone data in portable builds.
- Invalid response metadata, query control escapes, noncanonical DATA segmentation and unchecked profile types.
- Completed exchange body retention, ignored active/deadline limits and truncated final flushes.
- Listener termination after an invalid association, malformed configuration type crashes, oversized/FIFO configuration reads, and partial initialization after a write failure.

### Explicit boundaries

This remains a known-peer alpha. QLH1 upstream standardization, Feather native ql://, public/multi-client admission, unbounded streaming, persistent Node framework adapters, worker isolation and production/WAN qualification are not declared complete. PHP database drivers do not supply a database server.

## 0.1.0 — foundation

Initial QLH1 RAW reference framing over QLS6, pinned-peer static hosting, opt-in CGI/PHP-CGI adapters, CPAL attribution, examples and regression tests.
