# QLS6 fresh-association recovery qualification

The earlier Fedora candidate verified 365 of 375 QCS requests in the network
matrix. The ten failures were fresh suite-2 JSON calls at 3% configured loss.
The original 3-second caller deadline stays in force. [Earlier report](../reverse-traffic/README.md)

The seeded client trace reproduced both failures at 25 ms RTT. The cookie
reply arrived in 26 ms. Each failed request stayed in INIT/SERVER for about
2.98 seconds. It sent the first INIT flight immediately and retried after one
second. The two-second wait that followed exhausted the caller deadline before
a third flight could go out. The reported write timeout was the ensuing
deadline check. The trace records only flight kinds, timing, and timeout
outcomes. [Seeded traces](seeded-traces.jsonl)

Quantum Leap `103e5bc` gives QLS6 initiators a 400, 800, 1600, 3200, 4000,
4000 ms retry schedule for the base handshake. Python also uses this schedule
for OPEN/READY. Rust retains its existing OPEN/READY schedule. The retry
ceiling remains six sends of the original bytes. Fragment pacing, responder
gates, authentication, proof budgets, admission limits, legacy retry behavior,
and absolute deadlines are preserved.

The new regression test drops the initial transmission and the first retry of
one INIT fragment. On `0f37101`, the client timed out at three seconds. The
server waited out its separate four-second test deadline. On `103e5bc`,
the test completed in 1.24 seconds. [Control test log](regression-control.txt)

The exploratory cohort held the frozen server at the prior candidate and
alternated the two client builds across seeds 46322, 46324, and
46341–46352 at 25 ms RTT and 3% loss. The original retry client at `d02adef`
verified 23/28 measured requests, and the faster retry client at `103e5bc`
verified 28/28. Both clients verified all 14 priming calls. Their source builds
also differ in the later UDP buffer and charged-record index changes, so this
cohort is supporting evidence for the direct dropped-fragment regression.
[Paired seeds](paired-seeds.jsonl)

## Reproduce the seeded trace

Run from the QCS report checkout. `python` is the benchmark Python virtual
environment, `bundle` is the frozen candidate, and the two source variables
point to the selected client worktrees.

```bash
benchmark/ns-run.sh env "PYTHONPATH=$qcs_client:$ql_client" "$python" \
    benchmark/campaign/network_probe.py --checkout "$PWD" --bundle "$bundle" \
    --label "$label" --trial "$trial" --out "$log_dir" --rtt-ms 25 \
    --loss-percent 3 --workload data.json --fresh --trace-handshake
```

The netem seed is 46321 plus the trial number by default. The trace includes
each priming call and the two measured calls. Run the QCS-only loopback,
impairment, seeded bulk-loss and gallery commands in the prior report to
qualify a rebuilt overlay. The benchmark harness and results use [CPAL-1.0](../../LICENSE).

## Regression and portable bundle

Quantum Leap ran 542 Python tests with six skips. Rust passed 177 tests
with one privileged raw-carrier test ignored. The QCS application passed all
143 tests with bundled PHP. The separate portable-builder regression suite
passed all 11 tests. Cross-language streams verified under suites 1 and 2
with injected faults. The direct request also verified in both directions
under a 3-second deadline after the fault proxy dropped the same INIT
fragment twice. [Python](ql-python-tests.txt) · [Rust](ql-rust-tests.txt) ·
[QCS](qcs-tests.txt) · [Short-deadline interop](interop-short-deadline.jsonl)

The Ubuntu 24.04 production builder initially rejected the copied EXSLT
binary because its basename differs from the name of the Ubuntu package
that owns it. QCS `5cde11a` adds the EXSLT and ICU basename aliases. The
fallback still requires a matching copyright file and rejects ambiguous
notices. All 52 supplied runtime libraries map to the packages recorded in
the input bundle. [Initial build log](ubuntu-build-initial.txt.gz)

The production builder then produced a 336-entry bundle from the previously
verified PHP and Node runtime binaries. The native worker and Node binary
record mode 0755. A fresh Ubuntu 24.04 container mounted the bundle read-only
at a path containing spaces, with networking disabled and no system
Python/PHP/Node. It verified the manifest, ran the native worker, passed all
six suite-2 encrypted checks, initialized a site and validated its config.
The tested bundle uses source commits `f335c19` plus the QCS packaging fix
and Quantum Leap `c3366fc`. The source metadata still reports QCS 0.2.0
and Quantum Leap 6.2.3.
[Build](ubuntu-build.txt.gz) · [Smoke checks](ubuntu-smoke.txt) · [Input and output hashes](ubuntu-build-checks.txt)

To reproduce the production build, put the QCS and Quantum Leap source trees
in `qcs` and `ql` under a staging directory. Put the original bundle's
`runtimes` and `licenses` trees in `input`. Copy the PHP `source.json`
to `input/php-source` and the original `licenses/php/components` tree to
`input/php-source/licenses`. Copy [ubuntu-build.sh](ubuntu-build.sh) to
`build.sh` in staging. Mount that directory as `/data` in Ubuntu
24.04 and invoke `/bin/bash /data/build.sh`. The builder writes its result
to `output/qcs-bundle`. The [project smoke recipe](../../.github/workflows/tests.yml)
defines the clean-container layout.
