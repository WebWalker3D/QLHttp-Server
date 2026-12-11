# QLS6 and QCS performance campaign

The Fedora benchmark at QLHttp-Server commit `3e2dd04` is the immutable baseline. The optimization work is on `perf/qcs-0.2.1` in QLHttp-Server and `perf/ql-6.2.4` in Quantum Leap. The local candidate bundle keeps the base version metadata and records both source revisions in its manifest. It is a Fedora benchmark build.

[Original report](../README.md) · [Original validation](../results/validation.json) · [Build provenance](build-provenance.json)

## Isolated changes

| Experiment | Implementation under test | Measurement |
|---|---|---|
| Rust versus Python | Quantum Leap v6.2.3, release-mode Rust and the unchanged Python implementation | Same hybrid suite 2, UDP carrier, pinned ML-DSA identities, request bytes and session CLI. Run Rust/Rust, Python/Python and both interoperable pairings. |
| RTO deadline heap | Quantum Leap commit `aa65447` | Same source QCS on baseline and timer-only Quantum Leap. Remove scans over pending records from the normal RTO lookup and retain the existing retransmission and fast-loss policies. |
| Receipt wakeup | Quantum Leap progress-only commit `b9db0d7` and QCS `9bdcb56` | Same source QCS/QLS6 workloads with flush-aware receipt polling. Verify the response first and leave application event delivery and the receipt deadline intact. |
| Feedback decode | Quantum Leap feedback-only commit `a2cd52b` | Decode the authenticated ACK once inside the existing validation callback. Apply the decoded snapshot after the record layer accepts it. |
| Worker launcher | QCS `28fba4f` | Compare direct process execution, the frozen launcher and the native launcher. Compare PHP under both launchers and check all four effective limits and sanitized environment variables. |
| Portable Node mode | QCS `bd7d04a` | Normalize the copied Node mode to 0755 before writing the inventory. The benchmark overlay verifies the new manifest and exercises the same Node executable bytes. |
| Receive wakeup | Independent Quantum Leap experiment `c3dded0` | Explore a sub-millisecond readiness wait for QLS6 pacing deadlines. Preserve the socket fallback for large file descriptors. Measure separately before considering integration. |

The first timer regression run exposed an existing white-box test that changed a pending record's deadline directly. That bypassed the new index. The final change uses the index update for this test and covers stale entries, ACK removal and compaction. The initial failure is retained. [Initial timer regression log](timer-initial-regression.txt)

## Focused results

Three measured source trials per variant. Each trial measured 60 repeated JSON calls and three verified 8 MiB downloads after a separate warmup per workload. The source comparison uses the same Fedora Python and the same fixtures. CPU figures are for the server process tree.

| Source variant | JSON client-call P50 (ms) | 8 MiB median goodput (MiB/s) | Bulk server CPU (% of one core) |
|---|---:|---:|---:|
| Unchanged source control | 15.126 | 5.092 | 83.17 |
| RTO heap only | 14.828 | 5.178 | 82.20 |
| Receipt wakeup only | 4.669 | 5.059 | 83.76 |
| Feedback decode only | 15.209 | 4.899 | 82.67 |
| Initial combined source probe | 4.606 | 5.531 | 82.88 |
| Receive wakeup only | 15.441 | 5.304 | 83.54 |

The receipt experiment removed **10.46 ms** from the median JSON call and met the 5 ms source-client target. The RTO experiment removes the inspected generator scan and showed a small trial-level difference on this link. The ACK decode experiment measured 4.899 MiB/s. The receive wakeup increased the median goodput to 5.304 MiB/s, with higher JSON latency and no decrease in total bulk CPU utilization. The selected build retains the deadline heap, reusable receipt wakeup, launcher and Node mode normalization. It excludes both feedback-decode and receive-wakeup changes. None of the source variants reached 50 MiB/s.

Thirty measured launches per case followed three warmups. Executing `true` directly took **0.702 ms** at the median. The native wrapper plus `true` took **1.054 ms**, yielding an estimated **0.352 ms** of launcher overhead. The frozen wrapper plus `true` took **57.494 ms**. The same PHP-CGI invocation took **77.631 ms** through the frozen wrapper and **19.332 ms** through the native wrapper. Both launchers passed the direct policy probe for CPU, address space, core-dump and open-file limits, as well as removal of the tested loader and PyInstaller environment variables. All 150 measured launch outcomes verified.

The first complete QCS regression run hit a close-timing error in the single-request large response test. The optimized reusable receipt path could return after carrier feedback and before a peer close arrived. QCS now retains the prior bounded polling handoff in one-shot fetches and draining associations. The original failing run is preserved. [QCS initial regression log](qcs-regression.txt)

## Regression coverage

The selected changes passed all **143 QCS tests**. Quantum Leap Python ran **536 tests** with six environment-dependent skips in the default pass. Separate runs supplied the release Rust executable to the Python cross-language CLI and interoperability tests and exercised raw carriers with CAP_NET_RAW in a private network namespace. The default Rust suite passed **175 tests** and the normally ignored privileged fragmentation test passed separately. The selected frozen candidate passed its manifest check and all six encrypted bundle self-tests.

[QCS suite](selected-qcs.txt) · [Quantum Leap Python suite](selected-ql-python.txt) · [Quantum Leap Rust suite](selected-ql-rust.txt) · [Cross-language session tests](selected-interop-session.txt) · [Privileged carrier tests](selected-raw-carriers.txt) · [Frozen bundle verification](selected-build.txt)

## Native integration

The Rust library supplies stream open, write, finish, reset, close and event polling, and the wire tests exercise both directions with hybrid authentication. This gives QCS a viable narrow transport boundary. The QCS request parser, verified QLH1 state machine, routing and CGI handlers can stay in Python. The binding would need to own the carrier and its borrowed association together, expose bounded backpressure and pending progress, and map Rust terminal events and errors into the existing QCS client and server contracts. The current Rust CLI is an interoperability and measurement driver.

The native timings include the client process startup and the CLI's 500 ms authenticated close linger. Each direct trial reuses one authenticated session for 32 verified requests. Each bulk trial reuses one session for two verified streams. These are complete-session figures, with no implication of isolated QCS TTFB or per-record CPU latency. The impairment subset uses the same loopback and netem configuration for all four pairings, with warmup and repeated trials. Re-used netem seeds are part of the recorded trial configuration. The 1 MiB loopback probe and the 256 KiB impairment probe are reported separately.

The 24 loopback and 96 impairment trials all verified. On two 1 MiB streams the total loopback session wall clock was **1.261 s** for Rust/Rust and **1.314 s** for Python/Python. On two 256 KiB streams, the relative ordering changed with network conditions.

| Impairment profile | Rust/Rust session P50 (s) | Python/Python session P50 (s) |
|---|---:|---:|
| Loopback, 256 KiB | 0.713 | 0.788 |
| 10 ms RTT | 0.833 | 0.892 |
| 25 ms RTT, 0.1% configured loss, 50 Mbit/s | 1.353 | 1.543 |
| 50 ms RTT, 1% configured loss | 3.037 | 2.914 |
| 100 ms RTT, 3% configured loss, 10 Mbit/s | 8.650 | 8.082 |
| 200 ms RTT, zero configured loss, 100 Mbit/s | 7.433 | 4.561 |

The high-RTT Rust/Rust cohort also logged more retransmissions than Python/Python. Its two measured trials and the CLI wall clock establish a reason to profile recovery and pacing before changing the default backend. [Loopback raw data](native-loopback.jsonl) · [Impairment raw data](native-impairment.jsonl)

A separate loopback rerun transferred two 8 MiB streams per session. All 16 measured native/Python pairing trials verified. Python/Python took **6.205 s** and Rust/Rust took **6.555 s** at the median, including process startup and close linger. The larger workload confirms that the current native CLI path alone supplies no evidence for the 50 MiB/s QCS target. [8 MiB native comparison](native-8mib.jsonl)

## Wire behavior and follow-up

The QLH1 BODY_READY gate provides explicit receiver acceptance for a response body. Removing it would change how existing peers interpret DATA after RESPONSE_HEAD. A future revision could negotiate a bounded inline response form with an authenticated length and hash, while preserving receiver memory accounting, cancellation, request dispatch and the verified receipt. This campaign leaves the existing wire negotiation and crypto policy intact.

The current timer heap covers RTO deadlines. Fast-loss evidence scans, per-packet writes and stream credit are separate performance questions. The baseline flow-control and replay budgets remain in force. A wider window or changed pacing requires a new impairment comparison that also measures retransmissions, memory and recovery.

## Selected frozen bundle against `3e2dd04`

The repeated loopback matrix verified **19,692 requests** with zero measured errors. The candidate reached the JSON call and launcher targets. The 8 MiB bulk target remains open.

| QCS workload | Baseline | Selected candidate |
|---|---:|---:|
| Reused JSON client-call P50 | 15.30 ms | **4.82 ms** |
| Reused JSON verified response P50 | 4.59 ms | **3.34 ms** |
| Reused JSON request rate | 65.1 req/s | **208.2 req/s** |
| Cold JSON crypto-ready P50 | 27.95 ms | 28.04 ms |
| 8 MiB verified goodput | 4.77 MiB/s | **5.59 MiB/s** |
| 8 MiB CPU time per verified request | 1,468 ms | **1,190 ms** |
| PHP compute response P50 | 77.74 ms | **23.35 ms** |
| Form response P50 | 82.70 ms | **23.71 ms** |
| 256 KiB multipart response P50 | 136.40 ms | **69.55 ms** |
| Node compute response P50 | 112.93 ms | **55.12 ms** |

Candidate idle QCS RSS was **34.36 MiB**, up from **32.75 MiB**. The 8 MiB cell peaked at **88.08 MiB**, up from **86.28 MiB**. The Node cell peaked at **117.69 MiB**, up from **114.40 MiB**. These figures are process-tree observations across two Python builds. The release stream/body limits and cryptographic record budgets are unchanged. The RTO heap is bounded by the pending-record window, including its periodic compaction allowance.

### Sustained requests and gallery

The candidate verified **635,310 sustained requests** across the six endpoints and **1,728 gallery object responses**, with zero measured failures in either suite. QCS sustained **195.9 req/s** versus **61.2 req/s** at baseline. CPU time per QCS request fell from **4.01 ms to 2.24 ms**. On the gallery, QCS median page completion dropped from **228.25 ms to 135.63 ms**.

The sustained QCS response P99 rose from **6.97 ms to 24.18 ms** across the complete windows. The faster client reached the 90-request rollover threshold 30 times versus nine at baseline. Rollover requests accounted for **1.03%** of candidate requests and **0.98%** at baseline. Excluding those scheduled fresh associations by their recorded positions, established response P99 fell from **6.54 ms to 4.43 ms**. This distinguishes tail latency within an established session from tail latency caused by the existing association limit.

### Network qualification

The selected matrix verified **2,247 of 2,250** measured requests, compared with **2,250 of 2,250** in the baseline. All 36 recovery probes verified. In the 250 ms outage at 50 ms RTT, QCS retained the same association in all three attempts and the median interrupted response was **757.9 ms**, compared with **756.8 ms** for the baseline.

One 64 KiB request exhausted its 3-second deadline at 200 ms RTT and zero configured loss. Its headers had arrived. The next two requests in that trial hit the client's reconnect-required state. The other two trials in this cohort verified all six requests. The deadline and follow-on errors are retained as qualification findings.

| Network workload | Baseline | Selected candidate |
|---|---:|---:|
| Reused JSON client-call P50, 10 ms RTT | 56.18 ms | 45.59 ms |
| Reused JSON client-call P50, 50 ms RTT | 205.94 ms | 206.40 ms |
| Reused JSON client-call P50, 200 ms RTT | 814.98 ms | 807.84 ms |
| 1 MiB goodput, 10 Mbit/s cap | 0.662 MiB/s | 0.627 MiB/s |
| 1 MiB goodput, 50 Mbit/s cap | 0.819 MiB/s | 1.630 MiB/s |
| 1 MiB goodput, 100 Mbit/s cap | 1.428 MiB/s | 1.189 MiB/s |

The JSON rows use zero configured loss. The capped rows use 25 ms RTT and zero configured loss. The small capped cohorts show mixed results and include connection and congestion-window history.

The alternating recheck verified **12 of 12** requests with each build. It did not reproduce the timeout. The original build had a median of **1.165 s** and maximum of **2.149 s**. The selected build had a median of **1.631 s** and maximum of **2.914 s**. The results support retaining this condition as a release qualification issue. [Alternating recheck](network-recheck/trials.jsonl)

The larger independently seeded loss sweep verified all **216 requests**. The 0.1% setting produced 35 recorded drops for the candidate, compared with 39 at baseline. Candidate QCS goodput at 0%, 0.1%, 1% and 3% configured loss was **1.086, 1.437, 0.350 and 0.202 MiB/s**, respectively. The baseline measured **1.369, 0.793, 0.414 and 0.213 MiB/s**. The mix of gains and losses does not support a broad claim of improved bulk performance under loss.

[Full verification counts](combined/validation.json) · [Paired metrics](combined/comparison.csv) · [Bulk loss CSV](combined/bulk-loss.csv)

![Selected candidate loopback static goodput and latency](combined/loopback-static.svg)

The benchmark daemon restarted after the four 10 ms impairment scenarios completed. Those 162 trial rows were retained. The remaining network scenarios were run in a new private namespace with `--skip-scenarios 4`, advancing the seeded shuffle through the completed scenarios. The two run segments retain separate deployment metadata and traffic-control logs. The aggregated network results use both segments in schedule order.

### High-RTT receipt control and post-change profiling

The receipt control held the selected frozen server and selected Python transport fixed and alternated the two QCS client implementations. At 200 ms RTT and zero configured loss, the old receipt path verified **9 of 9** requests. The flush-aware path verified **8 of 9**, with one 3-second deadline. Median successful responses were **2.042 s** and **1.679 s**, respectively. Netem reported no drops in these trials. This reproduces the deadline with the flush-aware client in a small controlled cohort. It leaves high-RTT performance qualification open. The optimized receipt path is a campaign change pending qualification. [Receipt-only network control](receipt-network-control/trials.jsonl)

The selected frozen bulk sampling run verified six 8 MiB downloads in a median **1.377 s**. QLS6 session code appeared in **727 of 742** active server stack samples. The source call profile on independently verified 1 MiB requests still shows frame selection, ownership checks, socket processing and fast-loss evidence scanning among the hot paths. These profiles identify remaining implementation overhead after the RTO heap change. [Frozen stack samples](selected-bulk-profile/qcs-8mib-server.stacks) · [CPU profile summary](selected-bulk-profile/cpu-summary.json)

## Reproduction

Use the QCS benchmark's `ns-run.sh` for timing. Use Quantum Leap `v6.2.3` and QLHttp-Server `3e2dd04` as separate source checkouts for the controls. Compile the Rust executable with `cargo build --release --locked` using the repository toolchain.

```bash
# Run from the Quantum Leap campaign checkout, with qcs pointing at the QCS campaign checkout.
"$qcs/benchmark/ns-run.sh" "$python" tools/session_performance.py \
    --binary target/release/quantum-leap --python-source "$ql_baseline"
"$qcs/benchmark/ns-run.sh" "$python" tools/session_performance.py \
    --binary target/release/quantum-leap --python-source "$ql_baseline" \
    --network --trials 2 --size 262144

# Focused QCS source runs load exactly the selected source checkouts.
"$qcs/benchmark/ns-run.sh" env "PYTHONPATH=$qcs_variant:$ql_variant" \
    "$python" "$qcs/benchmark/campaign/probe.py" --bundle "$baseline_bundle" --label "$label"
cc -std=c11 -O2 -Wall -Wextra -Werror -o /tmp/qcs-native-worker "$qcs/scripts/native/process_worker.c"
"$qcs/benchmark/ns-run.sh" "$python" "$qcs/benchmark/campaign/probe.py" \
    --bundle "$baseline_bundle" --worker /tmp/qcs-native-worker
```

The benchmark-only frozen overlay is built with `freeze_candidate.py` using Python 3.14.10, PyInstaller 6.19.0 and cryptography 51.0.1, with the two campaign Python packages installed into a fresh virtual environment. It retains the original PHP and Node runtime files. For attribution, compare the source probe variants with one another. The original frozen baseline used Python 3.12.3, so comparison with the combined frozen overlay includes a Python toolchain change.

Run the workload commands from the original report against the candidate bundle, then validate the matrix and summarize the captured data. Select the campaign virtual environment for the QCS client. The profile commands in the original report are diagnostic probes independent of the workload matrix.

The campaign code, results and documentation are under [CPAL-1.0](../../LICENSE).
