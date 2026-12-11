# QLS6 reverse traffic and QLH1 response refills

The two supplied files came from Downloads. Their SHA-256 values are in [input-sha256.txt](input-sha256.txt). The exact patch applies to Quantum Leap v6.2.3 on `experiment/qls6-supplied-patch` at `9729820`. The integration experiments start from the local tested transport at `b0945ac` and retain its retry of the exact sealed record on a subsequent polling tick. The imported Rust changes also received that behavior. The original QCS and Quantum Leap campaign branches remain available as baselines.

Fedora reported both kernel socket-buffer ceilings at **4 MiB**. No host sysctl values were changed. The UDP buffer experiment requests buffers per leased socket and restores the caller's values on release. Rust uses its own owned carrier sockets. On Linux the reported kernel allocation ceiling can be twice the requested socket buffer size. The QLS6 application credit, record limits, handshake, and wire encoding are unchanged.

## Standalone transport kit

The supplied kit uses the default legacy QLS6 suite in its Python and Rust drivers. These numbers are verified 8 MiB response measurements within that harness. QCS uses hybrid suite 2 and is measured separately below.

| Standalone 8 MiB response | Local prior transport | Experiment |
|---|---:|---:|
| Python, exact supplied patch | 7.35 MiB/s | 14.81 MiB/s |
| Python, integrated reverse-traffic changes and socket buffers | 7.35 MiB/s | 15.41 MiB/s |
| Python, integrated changes including charged-record index | 7.35 MiB/s | 14.79 MiB/s |
| Rust, imported changes and exact sealed-write retry | 40.88 MiB/s | 101.93 MiB/s |

The Rust patched trials ranged from **96.35 to 103.69 MiB/s** with zero reported retransmissions. The old Rust trials ranged from **18.68 to 43.70 MiB/s**. The Python before/after records show the same reverse-traffic reduction as the supplied results, from **8,419 to 257 client records**. Python server CPU fell from about **120 to 58–59 ms per MiB**. The Fedora Python goodput was below the reported sandbox result even with the exact supplied patch.

[Prior Python](kit-python-prior.txt) · [Exact supplied Python](kit-python-supplied.txt) · [Prior Rust](kit-rust-control.txt) · [Integrated Rust](kit-rust-reverse.txt)

## QCS

QCS queued one 64 KiB DATA frame before a QLS6 poll with a 10 ms tick. When bulk receive feedback generated no application event, the sender could wait out that tick before refilling. This yields about **6.25 MiB/s** at one frame per full tick and can obscure otherwise substantial transport gains. The QLH1 experiment allows up to eight DATA frames per exchange per pump pass. Transport enqueue backpressure still stops the refill, and the code still sends DATA only after BODY_READY and verifies the same END and receipt commitments.

| QCS source variant, 8 MiB | Verified goodput (MiB/s) |
|---|---:|
| Prior QCS and prior transport | 5.75 |
| Prior QCS and credit coalescing only | 5.77 |
| Prior QCS and the complete unbuffered transport experiment | 5.72 |
| Bounded QCS refill with prior transport | 6.95 |
| Bounded refill with reverse-traffic and pacing changes | 12.92 |
| Bounded refill plus Python UDP buffer requests | 12.71 |
| Bounded refill, UDP buffers and charged-record index | 13.34 |

Each source row uses three trials of three verified 8 MiB requests. Both original-server QCS variants also verified all 12 requests in an alternating 200 ms, zero-loss comparison. The median stayed near 0.79 seconds. [High RTT source check](high-rtt.jsonl)

The socket and index differences on this machine are small in QCS compared with the combined effect of response refills and reduced reverse traffic. The 50 MiB/s result for Rust qualifies the transport fixture and leaves the Python-to-Rust integration overhead unmeasured. The binding remains separate from this experiment.
