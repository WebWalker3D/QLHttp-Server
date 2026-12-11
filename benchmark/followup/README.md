# QLS6 transport follow-up

The immutable Fedora baseline remains QCS commit `3e2dd04`. The matched source control for this round is Quantum Leap `a28cc4e`, with the QCS campaign client and its reusable receipt path. The previous frozen candidate is also retained as a control for the 200 ms check.

## High-RTT diagnosis

Source and frozen traces reproduced retransmission timeouts at 200 ms RTT with zero configured loss. Both receipt paths could encounter a timeout. Changing one polling cadence changes when the transport reaches the boundary, which explains why small receipt-only cohorts can disagree. Traces captured the server's `_send_one` hitting an expired write tick after sealing a record. The old path charged the record as sent and waited for its RTO before retrying. The selected changes keep the exact sealed bytes queued for the next tick, with no flight charge or attempt increment for a write that timed out. The ACK path also keeps authenticated feedback pending when its write tick expires. Tests force a write timeout and check both the retained state and the exact bytes on the next attempt.

The 10 and 25 ms RTO margin experiments each verified 12 of 12 requests in the untraced 200 ms, zero-loss source check, as did the 1 ms control. The 10 ms margin reduced maximum successful response time from **2.791 s to 1.738 s** in that sample. The traced comparison recorded six sender RTOs with the control and four with 10 ms. The 25 ms experiment reached **2.659 s** at the maximum. The selected change uses 10 ms. The RTO floor, ceiling, attempt budget, replay windows and wire format remain the same.

## Independent bulk experiments

Each row used three trials with three verified 8 MiB responses per trial. CPU is the median trial's server CPU time per response.

| Source variant | Verified goodput (MiB/s) | CPU per response (ms) |
|---|---:|---:|
| Control | 5.832 | 1,013.3 |
| Cache oldest fast-loss candidate | 5.750 | 923.3 |
| Defer stream frame assembly while blocked | 5.795 | 1,040.0 |
| Bounded ready-feedback receive burst | 5.709 | 1,153.3 |
| Cumulative-ACK prefix optimization, isolated repeat | 5.805 | 1,056.7 |

The cache keeps the oldest eligible send time until feedback or recovery changes eligibility. It saves roughly **9% server CPU per response** in this probe, with similar goodput. Deferred frame construction, the feedback burst and cumulative-ACK prefix processing remain separate experiments. The burst probe changes polling order and still uses a receive syscall per datagram. It supplies no evidence that kernel receive batching would improve this workload.

The pressure probe recorded scheduling blocks and time in blocking reads under each classification. In the traced 25 ms condition it attributed about **1.404 s** of blocking reads to a congestion-window block, **0.895 s** to pacing and **0.007 s** to stream credit. Instrumentation affects the absolute times. The faster pacing floor and smaller matched stream-credit experiments are diagnostic controls. Neither changes the selected limits or pacing.

## Rust timing without startup or close linger

The experimental drivers timed the verified request loop after establishing the hybrid QLS6 association, and stopped the clock before close. The peers, workloads and suite matched. Two 8 MiB streams took **5.615 s** with Python at both ends and **5.981 s** with Rust at both ends, at the median of two measured trials. The Rust direct-mode probe was faster for small transport messages. QCS uses streams. These results qualify the existing native transport behavior and do not measure a Python binding.

[In-driver timing records](native-timed.jsonl) · [Initial pressure trials](pressure-trials.jsonl)

## Selected frozen candidate

The alternating 200 ms qualification used the previous frozen candidate and the rebuilt transport, with six independently started associations per variant. The previous candidate verified **17 of 18** requests and recorded one request deadline. The selected build verified **18 of 18**. Median successful response time was **0.862 s** before and **0.789 s** after. The respective maxima for successful responses were **2.071 s** and **1.630 s**. Recorded kernel UDP receive errors and netem drops were zero in these trials.

The forced write-timeout test fails on the preceding transport because it charges a send attempt, and passes with the staged-record fix. The selected build passed the manifest check, all six encrypted self-tests, 143 QCS tests, and 539 Quantum Leap Python tests with three privileged-carrier skips in the default run.

[Alternating qualification records](qualification.jsonl) · [Forced timeout before](send-tick-unit-before.txt) · [Forced timeout after](send-tick-unit-after.txt)

### Loopback matrix

The selected build completed all 54 QCS loopback trial rows with no measured request errors. The reusable JSON path remains below 5 ms at the median. Bulk goodput improved modestly and remains below the 50 MiB/s target.

| Measure | Immutable Fedora baseline | Previous candidate | Selected follow-up |
|---|---:|---:|---:|
| Reused JSON client-call P50 | 15.30 ms | 4.82 ms | 4.80 ms |
| 8 MiB verified goodput | 4.77 MiB/s | 5.59 MiB/s | 5.80 MiB/s |
| 8 MiB server CPU per verified response | 1,468 ms | 1,190 ms | 1,032 ms |
| 8 MiB peak server process-tree RSS | 86.28 MiB | 88.08 MiB | 86.22 MiB |

The new bundle uses the same local Python toolchain as the previous candidate. The original frozen Fedora baseline used a different Python build.

### Impairment and recovery matrix

The full QCS workload subset verified **2,799 loopback requests**, **375 impairment requests** and **36 independently seeded bulk-loss requests**, with no measured errors. At 200 ms RTT and zero configured loss, the 64 KiB cell verified **all nine requests** at a median **0.789 s**. The immutable baseline verified nine at **1.631 s**. The previous candidate verified six and recorded one deadline with two reconnect-required follow-ons.

In the 250 ms outage at 50 ms RTT, the same QCS association remained usable in all three trials. The median interrupted response was **755.7 ms**, compared with **756.8 ms** at the immutable baseline. All six post-outage probes verified. The HTTP reference servers were not repeated in this follow-up because the changes are confined to the QLS6 subject.

[Matrix verification](candidate/validation.json) · [Loopback CSV](candidate/loopback.csv) · [Network CSV](candidate/network.csv) · [Bulk-loss CSV](candidate/bulk-loss.csv)

### Final isolation checks

A final source-only A/B held the ACK fix, fast-loss cache, RTO margin, request workload and deadline fixed. Adding the sealed-record retry improved the median 200 ms response from **1.477 s to 0.788 s** and the maximum from **2.514 s to 1.628 s**. Both variants verified all 12 measured requests. This isolates the retry change from the other selected transport changes.

On the isolated pressure repeat, loopback medians for control, lower pacing floor and smaller stream credit were **4.781, 4.877 and 4.969 MiB/s**. At 25 ms the corresponding medians were **1.691, 0.884 and 0.780 MiB/s**. The first sweep had some overlap with a separate probe. The repeat did not support a consistent gain for either change, and the pacing floor cannot bind when the sampled RTT exceeds 1 ms. The selected build retains its existing pacing floor and credit limits.

Rust passed **175 default tests** and the separately run privileged raw-fragmentation test. The privileged Python carrier suite passed **27 tests**. The optimization work is local, with the previous baseline and unsuccessful experiments retained.

[Sealed-record A/B](send-tick-trials.jsonl) · [Isolated pressure repeat](pressure-repeat.jsonl) · [Machine-readable summary](summary.json)

## Reproduction

Run each variant separately in the existing private namespace helper. The variant source checkout precedes any installed Quantum Leap package on `PYTHONPATH`. Keep the cryptography package, host CPU policy and QCS revision fixed.

```bash
benchmark/ns-run.sh env "PYTHONPATH=$qcs:$ql_variant" "$python" \
  benchmark/followup/receipt_trace.py --checkout "$qcs" --bundle "$frozen_control" \
  --source-server --trial 1 --label control --out "$output/trace-control"

benchmark/ns-run.sh env "PYTHONPATH=$qcs:$ql_variant" "$python" \
  benchmark/campaign/probe.py --bundle "$frozen_control" --label variant

benchmark/ns-run.sh env "PYTHONPATH=$qcs:$ql_variant" "$python" \
  benchmark/followup/pressure.py --bundle "$frozen_control" --out "$output/pressure"
```

The old-path receipt trace uses `--legacy-receipt`. Uninstrumented controls use `--no-trace`. The Rust timing driver is on Quantum Leap branch `experiment/qls6-in-process-timing`. Run its `tools/session_performance.py` with the release binary and same timing checkout as `--python-source` and `--size 8388608 --trials 2`. The Python and Rust in-driver timers use the same event boundaries.

The trace payloads are gzip-compressed JSON. The underlying QCS and Quantum Leap projects retain their existing CPAL-1.0 licenses and notices. [QCS license](../../LICENSE)
