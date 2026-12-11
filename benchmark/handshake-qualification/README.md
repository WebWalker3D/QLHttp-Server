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
[Exploratory paired seeds](paired-seeds.jsonl)

A second paired run compared `0f37101` and `103e5bc` exactly, holding the
frozen server, workload, seed, deadline and other client settings fixed.
Over six seeds, the prior client verified 8/12 requests and the repaired
client verified 12/12. Median call time including timeouts was 1.38 s
before and 0.79 s after. The slowest repaired call took 2.69 s.
[Exact paired seeds](exact-paired-seeds.jsonl)

## Fedora qualification

The frozen hybrid-suite candidate verified **375 of 375** measured requests
in the original QCS impairment matrix, up from **365 of 375**. All
**30 of 30** fresh requests at 3% loss verified over the 10–200 ms RTT
grid, compared with 20 of 30 before the retry change. All three interrupted
requests and six recovery probes verified. Median interrupted operation time
was 807.0 ms under the 250 ms outage at 50 ms RTT. The 1 MiB goodput results
at the three bandwidth caps stayed within 0.01 MiB/s of the prior candidate.
The independent 25 ms bulk-loss sweep verified all 36 responses, and the
gallery verified 216 objects. Bulk goodput at 1% and 3% configured loss was
0.486 and 0.216 MiB/s.

The frozen loopback run verified **2,799 of 2,799** responses. Established
JSON client-call P50 was **4.51 ms**, against 4.02 ms in the prior candidate.
Verified 8 MiB goodput was **12.07 MiB/s**, against 13.21 MiB/s in the
prior frozen run and 4.77 MiB/s at the immutable baseline. In the alternating source probe, median 8 MiB trial goodput was
12.86 and 11.55 MiB/s in the two prior runs, and 12.50 and 11.18 MiB/s
in the two repaired runs. The observed ranges overlap. Across those
same controls, all 36 bulk and 720 JSON requests verified. The four
JSON client-call medians were between 4.32 and 4.41 ms.
[Alternating source probes](loopback-paired.jsonl)

The standalone sustained rerun verified 2,181 requests at 145.3 req/s.
A same-environment alternating control verified all 4,236 sustained
requests across four five-second windows. The prior candidate ran at
213.1 and 211.3 req/s, and the repaired candidate at 212.9 and 209.6 req/s.
Median client-call latencies were 4.39–4.43 ms in those controls. The paired
results put the isolated sustained rerun into context.
[Paired sustained trials](sustained-paired) · [Validation counts](frozen/validation.json)
[Network summary](frozen/network.csv) · [Loopback summary](frozen/loopback.csv)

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
with one privileged raw-carrier test ignored. Dedicated privileged runs
passed the 27 Python carrier tests and the Rust raw-fragmentation test.
Suite-2 direct interop also passed both directions on raw IP protocol 253. The QCS application passed all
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
