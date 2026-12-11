# QLS6 reverse traffic and QLH1 response refills

The [fresh-association recovery report](../handshake-qualification/README.md) follows up on the loss failures documented here.

The two supplied files came from Downloads. The patch credits Claude Opus 5.5 and carries original commit ID `9057ff9892f43bc600e7f2df329832cf371b79b0`. Their SHA-256 values are in [input-sha256.txt](input-sha256.txt). The exact patch applies to Quantum Leap v6.2.3 on `experiment/qls6-supplied-patch` at `9729820`. The integration experiments start from the local tested transport at `b0945ac` and retain its retry of the exact sealed record on a subsequent polling tick. The imported Rust changes also received that behavior. The original QCS and Quantum Leap campaign branches remain available as baselines.

Fedora reported both kernel socket-buffer ceilings at **4 MiB**. No host sysctl values were changed. The UDP buffer experiment requests buffers per leased socket and restores the caller's values on release. Rust uses its own owned carrier sockets. On Linux the reported kernel allocation ceiling can be twice the requested socket buffer size. The larger kernel queue bounds are outside the application RSS measurements. The QLS6 application credit, record limits, handshake, and wire encoding are unchanged.

## Standalone transport kit

The supplied kit uses the default legacy QLS6 suite in its Python and Rust drivers. These numbers are verified 8 MiB response measurements within that harness. QCS uses hybrid suite 2 and is measured separately below.

| Standalone 8 MiB response | Local prior transport | Experiment |
|---|---:|---:|
| Python, exact supplied patch | 7.35 MiB/s | 14.81 MiB/s |
| Python, integrated reverse-traffic changes and socket buffers | 7.35 MiB/s | 15.41 MiB/s |
| Python, integrated changes including charged-record index | 7.35 MiB/s | 14.79 MiB/s |
| Rust, imported changes and exact sealed-write retry | 40.88 MiB/s | 101.93 MiB/s |
| Rust, experimental Python starting tokens and congestion limits | | 92.80 MiB/s |

The Rust patched trials ranged from **96.35 to 103.69 MiB/s** with zero reported retransmissions. The old Rust trials ranged from **18.68 to 43.70 MiB/s**. The Python before/after records show the same reverse-traffic reduction as the supplied results, from **8,419 to 257 client records**. Python server CPU fell from about **120 to 58–59 ms per MiB**. The Fedora Python goodput was below the reported sandbox result even with the exact supplied patch.

[Prior Python](kit-python-prior.txt) · [Exact supplied Python](kit-python-supplied.txt) · [Prior Rust](kit-rust-control.txt) · [Integrated Rust](kit-rust-reverse.txt)

A Rust-only control reduced the initial congestion window to 1,200 bytes,
the initial pacer tokens to 1,200 bytes and the slow-start threshold and
congestion window ceiling to 1 MiB. Three 8 MiB loopback trials ranged from
88.09 to 96.37 MiB/s and reported zero retransmissions. That isolates these
window settings within the Rust fixture. The original kit uses different
fixture bytes and verification implementations for Python and Rust. The
control is a benchmark-only patch. [Window control](rust-window-control.patch)
· [Window control trials](kit-rust-window-control.txt)

The suite-2 CLI fixture verified all 24 measured trials, with three trials
per direct/stream and sender/receiver combination. For the two 8 MiB
streams per association, median end-to-end times were **6.29 s** for
Python/Python and **6.48 s** for Rust/Rust. The CLI wall measurement includes
client startup and association teardown. Both stream drivers queue at most
32,000 bytes per stream per 10 ms tick, capping them near 6.1 MiB/s for two
streams when feedback does not return an application event. The pre-change
driver measured 6.21 s and 6.55 s, respectively. The candidate received
512 reverse records for the stream cohort, down from 16,782.
[Suite-2 8 MiB trials](hybrid-native-bulk.jsonl)

The suite-2 CLI impairment run verified **1,632** receipts in 96 measured
trials. Each stream trial sent two verified 256 KiB requests through one
association. Sender and receiver used the same fixture, suite and netem
settings per cohort. Rust and Python retained their independent default
congestion and timer policies.

| RTT, loss, cap | Python/Python median | Rust/Rust median |
|---|---:|---:|
| 10 ms, 0%, uncapped | 0.878 s | 0.767 s |
| 25 ms, 0.1%, 50 Mbit/s | 1.189 s | 0.994 s |
| 50 ms, 1%, uncapped | 2.048 s | 2.413 s |
| 100 ms, 3%, 10 Mbit/s | 9.787 s | 10.922 s |
| 200 ms, 0%, 100 Mbit/s | 4.317 s | 5.389 s |

The 100 ms, 3% loss cohort was slower than the earlier run and only has two
measured trials per pairing. These are complete CLI times, including
startup and teardown. [Suite-2 impairment trials](hybrid-native-impairment.jsonl)

## QCS

QCS queued one 64 KiB DATA frame before a QLS6 poll with a 10 ms tick. When bulk receive feedback generated no application event, the sender could wait out that tick before refilling. This yields about **6.25 MiB/s** at one frame per full tick and can obscure otherwise substantial transport gains. The QLH1 experiment allows up to eight DATA frames per exchange per pump pass. Transport enqueue backpressure still stops the refill, and the code still sends DATA only after BODY_READY and verifies the same END and receipt commitments.

| QCS source variant, 8 MiB | Verified goodput (MiB/s) | JSON client-call P50 (ms) |
|---|---:|---:|
| Prior QCS and prior transport | 5.76 | 4.46 |
| Prior QCS and credit coalescing | 5.78 | 4.19 |
| Prior QCS plus lazy feedback sealing | 5.78 | 4.16 |
| Prior QCS plus single-pass scheduler | 5.75 | 3.96 |
| Prior QCS plus rate-bounded pacing | 5.74 | 3.99 |
| Bounded QCS refill with prior transport | 6.97 | 4.46 |
| Bounded refill with reverse-traffic and pacing changes | 13.01 | 4.04 |
| Bounded refill plus Python UDP buffer requests | 12.79 | 3.91 |
| Bounded refill, UDP buffers and charged-record index | 13.42 | 4.12 |

Each source row uses three trials of three verified 8 MiB requests and
180 verified JSON requests. Bulk goodput is the median of the three
trial rates, calculated as 24 MiB divided by total client-call time. Both original-server QCS variants also verified all 12 requests in an alternating 200 ms, zero-loss comparison. The median stayed near 0.79 seconds. [High RTT source check](high-rtt.jsonl)

The socket and index differences on this machine are small in QCS compared with the combined effect of response refills and reduced reverse traffic. The 50 MiB/s result for Rust qualifies the transport fixture and leaves the Python-to-Rust integration overhead unmeasured. The binding remains separate from this experiment.

## Frozen loopback

The hybrid-suite frozen candidate verified all **2,799** measured QCS
loopback responses in **54** trial rows. The server retained its existing
single-peer, single-association architecture. The loopback comparisons
below use the same workload definitions and three measured trials per
cohort.

| Reused QCS workload | Fedora baseline `3e2dd04` | Previous candidate | Refill plus indexed transport |
|---|---:|---:|---:|
| 8 MiB goodput | 4.77 MiB/s | 5.80 MiB/s | **13.21 MiB/s** |
| 8 MiB response P99 | 1,857.58 ms | 1,412.24 ms | **626.84 ms** |
| 8 MiB server CPU per response | 1,468 ms | 1,032 ms | **490 ms** |
| 8 MiB interface TX bytes per verified response | 10,291,350 | 10,253,288 | **9,281,394** |
| 8 MiB peak server-tree RSS | 86.28 MiB | 86.22 MiB | **82.82 MiB** |
| 1 MiB goodput | 4.39 MiB/s | 5.53 MiB/s | **12.33 MiB/s** |
| JSON client-call P50 | 15.30 ms | 4.80 ms | **4.02 ms** |

The original frozen bundle and the two candidate builds use different
Python toolchains. The source A/B runs above provide the attribution
control. The candidate passed bundle verification and its six encrypted
suite-2 checks for static, HEAD, range, conditional, PHP and Node
responses. [Build and verification log](frozen-build.txt)

Fresh JSON crypto-ready P50 was 27.97 ms against 27.79 ms for the prior
candidate. Form and fresh Node worker request client-call P50s were 25.38
and 60.39 ms respectively. The earlier native launcher measured 0.35 ms
incremental overhead with the same tested limits and environment controls,
and the candidate carries that launcher. The executable bits on the bundled
Node binary were 0755. Idle process-tree RSS was 35.30 MiB, against 33.98
MiB in the prior candidate. Allocated bundle size was 302,841,856 bytes,
up 4,096 bytes from the prior candidate. [Launcher trials](../campaign/launcher.jsonl)
· [Footprint](frozen/footprint.json) · [Static figure](frozen/loopback-static.svg)

The gallery verified all 216 QCS object responses and brought page-operation
P50 from 228.25 ms at the immutable baseline to 64.91 ms. The sustained
test verified 3,346 QCS requests at **224.8 req/s**, against **61.2 req/s**
at baseline. Established response P99, excluding the first request on each
scheduled new association, was **3.54 ms**, against **6.54 ms** at baseline.
Including all those association rollovers, candidate P99 was **30.41 ms**.
The sustained comparator run recorded one HTTP/3 libcurl error and retained it.
[Gallery](frozen/gallery.csv) · [Sustained run](frozen/sustained.csv)

## Network qualification

The standard QCS impairment grid verified **365 of 375** measured requests
across 147 trial rows. Both the immutable baseline and the prior candidate
verified **375 of 375**. The ten errors were fresh JSON associations at
3% configured loss, two at each of 10, 25, 50, 100 and 200 ms RTT. The grid
reuses the same three seeds across RTT conditions, and those failures
clustered in the first and third seeds. The client
reported `_FlightTimeout: handshake write timed out` at its 3-second deadline.
The error text can arise when a handshake retry reaches the deadline. These
runs do not identify a failed socket write as the root cause.

All reused requests in the standard grid verified. All three interrupted
responses and all six subsequent recovery probes also verified. Median
interrupted operation time was **805.5 ms**, from **807.1 ms** in the prior
candidate. The outage lasted 250 ms at 50 ms configured RTT.

| 1 MiB, 25 ms RTT, zero configured loss | Fedora baseline | Prior candidate | Refill plus indexed transport |
|---|---:|---:|---:|
| 10 Mbit/s cap | 0.66 MiB/s | 0.73 MiB/s | **0.85 MiB/s** |
| 50 Mbit/s cap | 0.82 MiB/s | 2.72 MiB/s | 2.61 MiB/s |
| 100 Mbit/s cap | 1.43 MiB/s | 3.04 MiB/s | **3.29 MiB/s** |

The candidate’s established JSON client-call median ranged from 44.67 ms at
10 ms RTT to 805.67 ms at 200 ms RTT, both at zero configured loss. The refill
does not change QLH1’s response body authorization and receipt sequence.
[Network trials](frozen/network/trials.jsonl.gz) · [RTT figure](frozen/network-rtt.svg)

The independently seeded 25 ms RTT bulk-loss sweep verified all
36 measured 1 MiB responses. Candidate goodput at 0%, 0.1%, 1%, and 3%
configured loss was **3.56, 3.34, 0.49, and 0.21 MiB/s**, respectively.
The baseline measured **1.37, 0.79, 0.41, and 0.21 MiB/s**. The raw
netem records retain the actual drops per trial. [Bulk loss figure](frozen/network-bulk-loss.svg)

The 25 ms, 3% loss client/server cross-check verified 6/6 requests on
the prior frozen server with each client. The candidate frozen server
verified 5/6 with the prior client and 4/6 with the candidate client. This
localizes the observed failure to the candidate server combination in this
small cohort. Netem loss is seeded by packet sequence. Changing earlier
ACK and CREDIT traffic can change which handshake packets see drops, even
when the seed and configured loss percentage are identical.
[Cross-check](handshake-controls.jsonl)

The source-server ablation fixed the prior client and repeated the two
failing matrix seeds at 25 ms RTT. The prior source server and refill-only
server each verified 4/4 measured requests. The credit-only server,
the server with lazy ACK sealing added, the paced variant and the full
candidate each verified 3/4. All four regressed variants timed out on the
second measured association under seed 46322. Credit coalescing is the first
change that reproduces the failure in this control. A larger independent
seed cohort and a handshake packet trace are needed to distinguish a general
reliability change from the altered loss sequence on a small seeded grid.
[Source ablation](handshake-ablation.jsonl)

## Profile

The frozen sampling run verified twelve 8 MiB responses in a median
0.654 s. QLS6 session frames appeared in **733 of 770** recorded stacks.
In a separate process-CPU call profile, twelve verified 1 MiB responses
used 5.78 s of instrumented server CPU. QLS6 transport and wire code
accounted for 2.68 s of exclusive CPU and crypto glue plus shared guards
for 0.70 s. Native crypto calls visible to the profiler accounted for
0.07 s, and QCS file and handler Python for 0.007 s. These profiles
attribute the remaining cost to per-record bookkeeping and Python
dispatch, particularly frame selection, sending, ACK processing, and
ownership checks. Profiling overhead makes those CPU totals unsuitable
as uninstrumented performance measurements.
[Sampling stacks](profile/qcs-8mib-server.stacks) · [CPU profile](profile/cpu-summary.json)

## Regression and interoperability checks

Quantum Leap ran 541 Python tests with six skips. Rust passed 177 tests
with one raw-carrier test ignored in the serial run. The separate privileged
carrier checks passed 27 Python tests and the Rust raw-fragmentation test. An earlier parallel Rust
run hit a file-lock error in the resume/truncation test. Both logs are preserved.
QCS passed all 143 source tests with the bundled PHP runtime enabled and the frozen build’s six encrypted self-tests.
The stream interop harness verified both directions under both crypto suites
with seeded dropped, delayed, corrupted, and duplicated records. It also
exercised recovery from a dropped bootstrap READY.

[Python tests](ql-python-tests.txt) · [Serial Rust tests](ql-rust-tests-serial.txt)
· [Parallel Rust run](ql-rust-tests.txt) · [QCS tests](qcs-tests-with-bundled-php.txt) · [Suite 1](interop-suite-1.txt)
· [Suite 2](interop-suite-2.txt) · [Python carriers](python-raw-tests.txt) · [Rust carrier](rust-raw-tests.txt)

## Follow-up priorities

1. Qualify fresh suite-2 handshakes under loss before promoting the candidate.
   Keep independent client and server controls. Retain the existing handshake
   budgets and deadlines while isolating the cause.
2. Test a narrow in-process Rust session adapter. The current Rust session
   borrows its carrier for the association lifetime. An adapter should own
   both objects behind one handle and preserve single-owner operation. Map
   event polling, bounded enqueue and backpressure, finish/reset, drain,
   close/release, and failure state to QCS’s existing transport interface.
   Measure the adapter with both sides of the actual frozen QCS build.
3. Keep QLH1 BODY_READY on the current wire. It authorizes nonempty body
   transfer after the receiver has validated the head and applied its
   reservation policy. An explicit protocol revision could negotiate bounded
   response pre-authorization and fall back to the existing exchange when
   credit is unavailable. Test cancellation, rejection, memory bounds, and
   receipt integrity before comparing latency.

## Reproduction

Use local worktrees from the commits below. The two standalone kit runs use the
provided ZIP identified by SHA-256 above. The kit's Python driver verifies
SHA-256 and its Rust example compares the complete payload byte for byte. The
default Rust congestion window starts at 12,000 bytes and is capped at 8 MiB.
Python starts at 1,200 bytes and caps at 1 MiB. Compare before and after within
each implementation. The standalone figures do not isolate a language effect.

| QCS | Quantum Leap | Experiment |
|---|---|---|
| `f7941a7` | `b0945ac` | Prior campaign control |
| `f7941a7` | `dd7cbbe` | Credit coalescing |
| `f7941a7` | `f78ad6f` | Adds lazy feedback sealing |
| `f7941a7` | `9a9f4c0` | Adds single-pass scheduler |
| `f7941a7` | `5724c40` | Adds rate-bounded pacing |
| `f335c19` | `b0945ac` | Application refill alone |
| `f335c19` | `d02adef` | Refill with transport changes |
| `f335c19` | `9525bb4` | Adds leased socket buffers |
| `f335c19` | `0f37101` | Adds the charged-flight index |

```bash
# Run in the QCS campaign report checkout.
runner=$PWD/benchmark/ns-run.sh

"$runner" env "PYTHONPATH=$qcs_variant:$ql_variant" "$python" \
    benchmark/campaign/probe.py --bundle "$baseline_bundle" --label "$label"

"$runner" "$python" -I "$kit/qls6_bench.py" "$ql_variant" --mib 8 --trials 3
# In a disposable Rust worktree, copy the supplied .rs to examples/ and build it.
cp "$kit/qls6_bench.rs" "$ql_variant/examples/"
# For the window control only, apply rust-window-control.patch to a disposable Rust checkout at 0f37101.
cargo build --manifest-path "$ql_variant/Cargo.toml" --release --locked --example qls6_bench
"$runner" bash "$kit/rust_bench.sh" "$ql_variant" 8 3

# Install the selected Python sources into the freeze virtual environment.
"$freeze_python" -m pip install --no-deps --force-reinstall "$ql_variant" "$qcs_variant"
(
    cd "$qcs_variant"
    "$freeze_python" benchmark/campaign/freeze_candidate.py \
        --bundle "$baseline_bundle" --ql "$ql_variant" --out "$bundle"
)
"$bundle/bin/qcs" verify-bundle

"$runner" "$freeze_python" benchmark/run.py --bundle "$bundle" --out "$out/loopback" --endpoints qcs
"$runner" "$freeze_python" benchmark/run.py --bundle "$bundle" --out "$out/network" --endpoints qcs --phase network
"$runner" "$freeze_python" benchmark/run.py --bundle "$bundle" --out "$out/bulk-loss" --endpoints qcs --phase network --loss-check
"$runner" "$freeze_python" benchmark/run.py --bundle "$bundle" --out "$out/gallery" --endpoints qcs --gallery
"$runner" "$freeze_python" benchmark/sustain.py --bundle "$bundle" --out "$out/sustained"
"$python" benchmark/summarize.py "$out"
"$python" benchmark/reverse-traffic/validate_candidate.py "$out" > "$out/validation.json"
"$python" benchmark/campaign/compare.py benchmark/results "$out" --endpoints qcs

# Shared suite-2 direct and stream CLI fixtures with cryptographic verification.
(
    cd "$ql_variant"
    cargo build --release --locked
    "$runner" "$python" tools/session_performance.py --binary target/release/quantum-leap \
        --python-source "$ql_variant" --size 8388608
    "$runner" "$python" tools/session_performance.py --binary target/release/quantum-leap \
        --python-source "$ql_variant" --size 262144 --network --trials 2
)

# Vary server and client separately for the 25 ms / 3% fresh-handshake check.
"$runner" env "PYTHONPATH=$qcs_client:$ql_client" "$python" benchmark/campaign/network_probe.py \
    --checkout "$PWD" --bundle "$bundle" --label "$label" --trial "$trial" \
    --out "$out/handshake-$label-$trial" --rtt-ms 25 --loss-percent 3 --workload data.json --fresh
# Source-server ablation uses the same command with these two additional arguments:
#   --server-source "$qcs_server" --transport-source "$ql_server"

"$runner" env "PYTHONPATH=$qcs_variant:$ql_variant" "$python" benchmark/diagnose.py \
    --bundle "$bundle" --out "$out/profile" --bulk-rerun
"$python" benchmark/profile_summary.py "$out/profile" > "$out/profile/cpu-summary.json"
```

The original Fedora benchmark remains available at `3e2dd04`. This rerun
targets the affected QCS endpoint and uses the original workload definitions
and network schedule. The frozen overlay's version strings remain those of
the original packaging. Identify this experiment by its two source commits
and build log.

The campaign harness, results and documentation are under [CPAL-1.0](../../LICENSE).
