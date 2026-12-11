# QLS6 and QCS performance campaign

The Fedora benchmark at QLHttp-Server commit `3e2dd04` is the immutable baseline. The optimization work is on `perf/qcs-0.2.1` in QLHttp-Server and `perf/ql-6.2.4` in Quantum Leap. The local candidate bundle keeps the base version metadata and records both source revisions in its manifest. It is a Fedora benchmark build.

[Original report](../README.md) · [Original validation](../results/validation.json)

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

## Native integration

The Rust library supplies stream open, write, finish, reset, close and event polling, and the wire tests exercise both directions with hybrid authentication. This gives QCS a viable narrow transport boundary. The QCS request parser, verified QLH1 state machine, routing and CGI handlers can stay in Python. The binding would need to own the carrier and its borrowed association together, expose bounded backpressure and pending progress, and map Rust terminal events and errors into the existing QCS client and server contracts. The current Rust CLI is an interoperability and measurement driver.

The native timings include the client process startup and the CLI's 500 ms authenticated close linger. Each direct trial reuses one authenticated session for 32 verified requests. Each bulk trial reuses one session for two verified streams. These are complete-session figures, with no implication of isolated QCS TTFB or per-record CPU latency. The impairment subset uses the same loopback and netem configuration for all four pairings, with warmup and repeated trials. Re-used netem seeds are part of the recorded trial configuration. The 1 MiB loopback probe and the 256 KiB impairment probe are reported separately.

## Wire behavior and follow-up

The QLH1 BODY_READY gate provides explicit receiver acceptance for a response body. Removing it would change how existing peers interpret DATA after RESPONSE_HEAD. A future revision could negotiate a bounded inline response form with an authenticated length and hash, while preserving receiver memory accounting, cancellation, request dispatch and the verified receipt. This campaign leaves the existing wire negotiation and crypto policy intact.

The current timer heap covers RTO deadlines. Fast-loss evidence scans, per-packet writes and stream credit are separate performance questions. The baseline flow-control and replay budgets remain in force. A wider window or changed pacing requires a new impairment comparison that also measures retransmissions, memory and recovery.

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

Run the workload commands in the [original report](../README.md) against the candidate bundle, then validate the matrix and summarize the captured data. Select the campaign virtual environment for the QCS client. The profile commands in the original report are diagnostic probes independent of the workload matrix.
