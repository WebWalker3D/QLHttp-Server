# QCS 0.2.1 and Quantum Leap 6.2.4 release qualification

The QCS candidate branch is local. The QCS wheel pins Quantum Leap to
`5679e658b9d2d7ee7e23b75d07cb265931ffb813`. The [upstream candidate branch](https://github.com/WebWalker3D/Quantum-Leap/tree/candidate/6.2.4) now exposes that exact commit.
The portable bundle embeds the pinned source and can be verified offline.

## Portable artifact

The production builder ran on Ubuntu 24.04 using the pinned QCS and
Quantum Leap source revisions and the previously qualified PHP and Node
binaries. The clean smoke test verified the compressed archive's SHA-256,
extracted the archive, and ran the packaged self-test in an offline
Ubuntu 24.04 container with the extracted bundle mounted read-only.
The binary reports QCS 0.2.1 and Quantum Leap 6.2.4. It verified static
serving, HEAD, byte ranges, conditional responses, PHP and Node through
the encrypted hybrid suite. [Archive checks](portable-archive-smoke.txt)

The [Fedora qualification](../handshake-qualification/README.md) established
375 of 375 verified impairment requests on the same application and transport
implementation before the version metadata update.

## WordPress acceptance

The portable candidate served a disposable installation over pinned
hybrid suite-2 QCS. MariaDB 11.4.14 ran in a rootless Podman container
with its port mapped only to `127.0.0.1`. The [request log](wordpress.jsonl)
records verified response bytes and hashes for these operations:

- Install WordPress 7.1.5 and authenticate its administrator.
- Upload a PNG as authenticated multipart media and compare the retrieved
  bytes with the original.
- Run the WordPress 7.2 core updater from the authenticated admin form,
  complete its database migration, then reopen the authenticated dashboard.
- Retrieve the same uploaded media and verify bytes again.

The fixture used published WordPress archives verified against pinned
SHA-256 hashes and the upstream release checksums. Its must-use plugin
supplies the update descriptor with a local archive. WordPress's own
upgrader performs the file replacement and database migration. That
fixture isolates the application compatibility test from the live
WordPress update service. [WordPress release archive](https://wordpress.org/download/releases/)

Run [prepare_wordpress.py](prepare_wordpress.py) with the WordPress 7.1.5
tar.gz, WordPress 7.2 ZIP, a new work directory and a disposable MariaDB
instance. The database env file supplies `MARIADB_DATABASE`,
`MARIADB_USER`, and `MARIADB_PASSWORD`. Give QCS fresh fixture identities,
set its root to the generated `wordpress` directory, enable bundled PHP,
set a 55-second PHP handler timeout and a 60-second request timeout, and
use authority `demo.ql:443`. Start the server, then run
[wordpress_smoke.py](wordpress_smoke.py) with the client TOML and the generated
WordPress root. The client uses the installed candidate QCS and Quantum Leap
modules, including their ordinary QLH1 response verification.

## Source and native packages

The Quantum Leap release packager produced the 6.2.4 Linux binary archive,
source archive, wheel, and release manifest from a clean commit. The
distribution check ran 542 tests with six platform or optional skips and
exercised the installed command-line entry points and both crypto suites.
QCS passed all 144 tests with bundled PHP and Node.

The QCS source archive and wheel built from a clean committed tree. A
process-local Git URL rewrite to a shallow local mirror resolved the exact
dependency commit without changing wheel metadata. `pip check` passed, and
the installed wheel passed all six encrypted self-tests. The Ubuntu bundle
was built earlier from `a5e350e` with the same runtime code and the same
Quantum Leap commit. Subsequent QCS changes add qualification evidence,
test tooling, and release documentation.
[Dependency metadata](qcs-pin-versions.txt) · [Wheel self-test](qcs-wheel-smoke.txt)
· [QCS tests](qcs-regression.txt) · [Quantum Leap distribution evidence](ql-python-verification.json)

The local candidates are in `/home/blaine/qcs-0.2.1-candidate` and
`/home/blaine/quantum-leap-6.2.4-candidate`.
[QCS checksums](qcs-SHA256SUMS.txt) · [Quantum Leap checksums](quantum-leap-SHA256SUMS.txt)

## Fresh formal verification

The pinned ProVerif 2.05 source passed its CI checksum check and built in
Ubuntu 24.04. A fresh run completed all 13 scenarios and matched all
104 expected outcomes, including the expected attack witnesses in the
signature-removal controls. The recorded-evidence checker verified every
result and stdout hash. The generated source models matched the committed
models byte for byte. [Full matrix and logs](formal-results/summary.json)

Rust passed 177 tests with one privileged raw-carrier test ignored in
the ordinary run. The preceding handshake qualification passed the
dedicated privileged carrier test and hybrid raw-IP interop. The packaged
6.2.4 native binary also passed its hybrid IPv4 demo in an offline Ubuntu
24.04 container. [Rust tests](ql-rust-tests.txt) · [Native archive check](ql-native-ubuntu.txt)

## Release workflow rehearsal

QCS `58e56b3` replaces the CI assertion for Quantum Leap 6.2.3 with a
check against the installed Git dependency's URL and exact commit. The
portable CI smoke step exercises the packaged native worker. Clean source
checkouts passed the same dependency and license assertions, all 144 QCS
tests, and all six hybrid self-tests on Python 3.11, 3.12, and 3.13.
The local Python runs used the previously qualified portable PHP and
Node binaries and a local mirror of the exact Quantum Leap dependency.
[Python 3.11](rehearsal/ci-python-3.11.txt) · [Python 3.12](rehearsal/ci-python-3.12.txt) · [Python 3.13](rehearsal/ci-python-3.13.txt)

The clean-host smoke step ran against the extracted archive in an offline
Ubuntu 24.04 container, including the native worker, relocation and
site configuration checks. The Quantum Leap Linux archive ran four
loopback demos on offline Ubuntu 22.04 across IPv4 and IPv6, with both
crypto suites. [QCS clean-host log](rehearsal/qcs-clean-host-smoke.txt) · [Native demos](rehearsal/quantum-leap-native-ubuntu22.txt)

In an isolated local checkout, an empty activation commit with the exact
subject required by Quantum Leap CI passed the release version and asset
gates. Its tree matches the qualified `5679e65` source exactly. The gate
rejected the candidate branch ref for release activation. The rehearsal
ran the workflow's local checks up to the publication boundary.
[Preflight log](rehearsal/quantum-leap-preflight.txt)

Both candidate histories descend from upstream main. The Quantum Leap
candidate was imported into a full clone because the working checkout was
shallow. Both projects were exported as standalone Git bundles and validated
by fresh offline clones. Those source handoff files are local at
`/home/blaine/ql-qcs-release-handoff`, with exact checked-out commits and
[checksums](rehearsal/source-bundle-SHA256SUMS.txt).
[Ancestry](rehearsal/upstream-ancestry.txt) · [Offline source checks](rehearsal/source-bundle-checks.txt)

Quantum Leap `5679e65` was pushed to its non-release candidate branch.
A fresh virtual environment installed the QCS wheel with the exact GitHub
dependency and passed all six encrypted self-tests. This install used the
public GitHub URL without a local mirror.
[Installed source](public-pin-versions.json) · [Installed-wheel self-test](public-pin-smoke.json) · [Hosted CI](https://github.com/WebWalker3D/Quantum-Leap/actions/runs/48827362788) Moving an explicit
release activation commit to a branch matched by the Quantum Leap release
workflow is a distinct action that can publish a release.
