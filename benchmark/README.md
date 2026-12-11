# Quantum Content Server 0.2.0 performance benchmark

## Executive summary

On this Fedora 44 workstation, QCS over Quantum Leap 6.2.3 delivered correct responses in all **19,692 measured loopback requests**. Across the accepted benchmark runs, **661,736 measured requests** passed status and body verification. Its single-peer, one-at-a-time path was slower than the reference servers on loopback. A reused JSON request took **4.59 ms** to verify and **15.30 ms** to return through the QCS client, compared with **0.077 ms** to receive the response and **0.086 ms** to return through the HTTPS client. QCS delivered **4.77 MiB/s** on 8 MiB downloads, compared with **701 MiB/s** for HTTPS and **340 MiB/s** for HTTP/3. These are warm filesystem, same-machine measurements.

QCS used **32.75 MiB** of idle process-tree RSS, below the persistent Node reference’s **61.72 MiB** and the combined Nginx/PHP-FPM stack’s **72.61 MiB**. Nginx serving HTTP, HTTPS and HTTP/3 together used **15.19 MiB**. The fresh PHP and Node tests show how much of QCS’s dynamic response time comes from starting the application process and its launcher.

[Loopback CSV](results/loopback.csv) · [Impairment CSV](results/network.csv) · [Coverage and integrity checks](results/validation.json)

## System and scope

- Fedora 44 Workstation, x86-64, AMD Ryzen 5 7430U with 6 cores and 12 hardware threads, roughly 14 GiB of usable RAM. The desktop remained running. Client and server shared the host and used the existing CPU affinity and powersave governor. The recorded starting load average for the loopback run was 0.38, 0.67, 0.83.
- The server under test was the installed frozen **QCS 0.2.0 / Quantum Leap 6.2.3 / CPython 3.12.3** bundle with hybrid QLS6 suite 2 and distinct pinned ML-DSA-65 identities. The retained harness imports the QCS source client from the matching source checkout, with **CPython 3.14.10**, Quantum Leap 6.2.3 at commit `151ffb7e9549465cb1704d0283c59fc696da2432`, and cryptography 51.0.1. The HTTP clients used Fedora libcurl 8.18.0 with OpenSSL 3.5.9, ngtcp2 1.22.1 and nghttp3 1.19.0. HTTP/3 was forced and the version was checked on each successful response.
- The Nginx 1.30.8 deployment used one worker with `sendfile on`, a single static site exposed over HTTP/1.1, HTTPS and HTTP/3, and a separate plaintext FastCGI virtual server on the same process tree. TLS used 1.3 with a locally trusted ECDSA certificate and fresh-session resumption disabled. Apache 2.4.71 used event MPM with one process and 25 worker threads. Apache served static content over HTTP/1.1. The persistent Node HTTP reference used the same bundled **Node v24.22.3** available to QCS. The installed system Node v22.22.2 is included in the package footprint inventory.
- FPM used Fedora **PHP 8.5.13**, its installed modules and a small dynamic pool with two starting workers, up to five. Fresh PHP on QCS and the HTTP gateway used the same bundled **PHP-CGI 8.4.27** and bundled INI. The HTTP fresh-Node route used the bundled Node worker module and the same V8 heap flag and application code as QCS. The QCS routes retained their normal launcher and worker limits. Runtime versions and pool sizes contribute to differences across deployments. All measured endpoint launches ran as the same unprivileged account.
- The frozen server passed all six encrypted self-tests. Its `verify-bundle` check reported `runtimes/node/bin/node.real`. The installed file’s SHA-256 and length match the manifest, and its mode is **0755** versus manifest **0777**. The measurements use the installed mode and binary. Apache’s first smoke configuration lacked `mod_unixd`. The corrected smoke test and measured runs used it.
- QCS serves one configured peer and one association at a time. The comparisons use one outstanding request, including on HTTP/3. Multi-peer throughput, concurrent sessions, HTTP/3 multiplexing, and browser-style parallel asset downloading are outside the comparison. QCS’s stock server drains after 100 requests per association. The finite single-association loopback blocks stay below that cap. The fixed-duration run explicitly rotates QCS associations and records the rotations.

## Workloads and measurement

All servers used one set of deterministic files. The binary fixtures span 1 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB and 8 MiB. The matrix includes static HTML and JSON, two CSS, two JavaScript and two image assets in the small page, a separate larger gallery, ETag revalidation, and a 1 KiB byte range of a 1 MiB file. The PHP script sums integers, reads URL-encoded form data, and hashes a 256 KiB multipart upload. The Node module computes the same integer sum for each Node execution model. Each measured result checks status, decoded response-body length and SHA-256. Range checks also require the expected `Content-Range`. Timed page operations fetch all assets in fixed order and verify each body.

Each main loopback cell has three independently primed, randomized trials with three workload-specific warmups per trial. Counts per trial range from five 8 MiB downloads to ninety short requests, with twenty for each cold workload. Cold QCS charges the full pinned QLS6 session establishment and first QLH1 setup to the request. Cold HTTP uses a new connection without TLS resumption. Reused sessions have an untimed JSON priming request. For conditional requests the primer also supplies the implementation’s own ETag. File-cache warming is intentional. The Python harness and libcurl handle persist across operations, including cold tests. Server startup is a separate process-launch-to-ready measurement.

- **TTFB** is libcurl’s first response byte or the first QLH1 exchange-stream response data delivered to the client, including request upload when applicable. It describes client observation at each API boundary. For a nonempty QLH1 response, the first exchange message is a response head.
- **Response time** ends at libcurl’s transfer-complete timestamp or after QCS verifies the complete response, immediately before sending its receipt. **Client call** includes QCS receipt handling, and **operation time** includes orchestration, the comparison hash and any fresh QCS teardown. The page operation adds all object calls. QCS’s own mandatory response verification remains included. Hashing against the common fixture is outside the per-response transport clock and inside the aggregate throughput clock.
- **Requests/s** and **MiB/s** use verified requests or response payload bytes per sampling window. The summary reports the median trial rate and its range. Latency percentiles pool successful responses within a cell and use linear interpolation. The CSVs include P50, P95 and P99 for TTFB, response, call and operation time. Large-file and impairment cells have few observations and their tail percentiles are descriptive.
- **CPU** is Linux process-tree user plus system time, including reaped children. Utilization is relative to one logical core. The kernel exposes this counter with 10 ms granularity on this machine. A zero timing delta in a short reference window means the measurement is below resolution. **RAM** is summed process-tree RSS sampled about every 15 ms. Shared pages can be counted more than once, transient peaks can fall between samples, and a server can retain allocations from a previous workload.
- **Bytes on the interface** are the isolated loopback TX delta during the measured window. This counts both directions once and includes delivered headers, acknowledgments, encryption overhead and retransmissions. It is a Linux interface-accounting measure with no physical link framing. With netem, packets discarded before interface transmission are reflected in `tc` drop counters. The recorded TX count excludes prime and warmup exchanges.
- **Connection and cryptographic setup** use libcurl `CONNECT_TIME_T` and `APPCONNECT_TIME_T`, and elapsed time to a ready QLS6 connection for QCS. QLS6 ready includes cookie/proof flights and authenticated OPEN/READY. HTTPS’s reported application connect time includes TCP setup. The incremental TLS time is the difference on the same request. QLS6 and TLS timings include different protocol steps and identity-provisioning models.
- **Errors** include status/length/hash mismatches, protocol errors and timeouts. Invalid reusable-session priming blocks the measured trial and is counted as a setup failure. One failed object ends that page operation. There are no application-level retries in the main matrix. libcurl may reconnect internally, so connection counts remain available in the raw results.

## Loopback results

### Static JSON and 8 MiB transfers

The JSON and file rows use an established session. Response P95 and P99 are in the CSV alongside per-cell resource and wire data.

| Endpoint | JSON TTFB P50 (ms) | JSON response P50 (ms) | JSON client call P50 (ms) | JSON req/s | 8 MiB response P50 (ms) | 8 MiB goodput (MiB/s) |
|---|---:|---:|---:|---:|---:|---:|
| QCS with handlers | 3.139 | 4.587 | 15.300 | 65.1 | 1,626 | 4.77 |
| QCS static-only | 3.181 | 4.764 | 15.498 | 64.6 | 1,579 | 4.95 |
| Nginx HTTP/1.1 | 0.044 | 0.065 | 0.073 | 11,321 | 3.83 | 1,010 |
| Nginx HTTPS | 0.054 | 0.077 | 0.086 | 10,071 | 7.40 | 701 |
| Nginx HTTP/3 | 0.065 | 0.100 | 0.110 | 7,479 | 21.11 | 340 |
| Apache HTTP/1.1 | 0.085 | 0.106 | 0.115 | 7,627 | 4.26 | 936 |
| Node HTTP/1.1 | 0.162 | 0.181 | 0.189 | 4,225 | 8.95 | 602 |

![Reused loopback response time and goodput by file size](results/loopback-static.svg)

| File | QCS P50 (ms) | HTTPS P50 (ms) | HTTP/3 P50 (ms) |
|---|---:|---:|---:|
| 1 KiB | 4.79 | 0.086 | 0.123 |
| 64 KiB | 15.51 | 0.142 | 0.365 |
| 256 KiB | 52.38 | 0.292 | 1.185 |
| 1 MiB | 210.01 | 0.902 | 4.489 |
| 4 MiB | 809.53 | 3.916 | 12.06 |
| 8 MiB | 1,626.36 | 7.404 | 21.11 |

The QCS 8 MiB path used about **1,468 ms of server CPU per response** and **10.29 MB** of loopback TX. HTTP/3 used **14 ms** and **8.64 MB**, respectively. QCS averaged **82.7 MiB** of process-tree RSS in that cell and reached **86.3 MiB**. HTTP/3 averaged **23.8 MiB** and reached **24.0 MiB**. On the small JSON response, median wire bytes per verified request were **3,290** for QCS, **481** for HTTPS and **484** for HTTP/3.

QCS returned the same 304, 206 and page bytes as the references. QCS’s verified conditional response had a **3.91 ms** median and its 1 KiB range response a **5.79 ms** median, compared with **0.071 ms** and **0.079 ms** over HTTPS. The seven-object small page took **108.4 ms** per verified page on QCS and **0.739 ms** on HTTPS. See the gallery results for a page with larger images.

### Dynamic requests on reusable connections

| Endpoint and execution model | Workload | TTFB P50 (ms) | Response P50 / P95 / P99 (ms) | Req/s |
|---|---|---:|---:|---:|
| QCS, fresh bundled PHP-CGI | PHP compute | 76.65 | 77.74 / 82.89 / 103.58 | 11.1 |
| Node HTTP gateway, fresh bundled PHP-CGI | PHP compute | 20.29 | 20.36 / 23.89 / 25.26 | 47.0 |
| Nginx, persistent PHP-FPM | PHP compute | 0.134 | 0.155 / 0.232 / 0.275 | 5,540 |
| QCS, fresh bundled PHP-CGI | Form | 81.58 | 82.70 / 90.78 / 93.05 | 10.6 |
| HTTP gateway, fresh bundled PHP-CGI | Form | 19.87 | 19.94 / 22.54 / 24.32 | 49.5 |
| Nginx, persistent PHP-FPM | Form | 0.129 | 0.152 / 0.188 / 0.222 | 5,614 |
| QCS, fresh bundled PHP-CGI | Multipart | 134.77 | 136.40 / 146.78 / 169.80 | 6.83 |
| HTTP gateway, fresh bundled PHP-CGI | Multipart | 23.05 | 23.14 / 26.70 / 27.37 | 42.5 |
| Nginx, persistent PHP-FPM | Multipart | 1.540 | 1.565 / 1.734 / 1.845 | 623 |
| QCS, fresh bundled Node | Node compute | 111.88 | 112.93 / 146.04 / 178.68 | 7.98 |
| HTTP gateway, fresh bundled Node | Node compute | 50.40 | 50.45 / 56.45 / 58.44 | 19.7 |
| Node HTTP, persistent | Node compute | 0.073 | 0.090 / 0.147 / 0.207 | 8,579 |

![Dynamic loopback latency by execution model](results/loopback-dynamic.svg)

### Cold JSON, startup, memory and installed footprint

| Endpoint | TCP connect P50 (ms) | Crypto-ready P50 (ms) | Response P50 (ms) | Fresh req/s |
|---|---:|---:|---:|---:|
| QCS | — | 27.95 | 32.07 | 23.1 |
| Nginx HTTP/1.1 | 0.045 | — | 0.110 | 6,411 |
| Nginx HTTPS | 0.048 | 0.910 | 1.015 | 882 |
| Nginx HTTP/3 | — | 1.065 | 1.309 | 724 |
| Apache HTTP/1.1 | 0.042 | — | 0.164 | 4,722 |
| Node HTTP/1.1 | 0.046 | — | 0.284 | 2,799 |

QCS’s median QLH1 setup completed at **29.12 ms** from start of the cold operation. Its measured call ended at **42.83 ms** before a median **0.48 ms** teardown. The HTTP/3 curl connect marker is retained in CSV and represents QUIC connection progress.

| Process or deployment component | Median spawn-to-ready (ms) | Idle RSS (MiB) | Installed footprint boundary | Apparent MiB |
|---|---:|---:|---|---:|
| QCS with handlers | 100.6 | 32.75 | Entire standalone bundle | 286.66 |
| QCS static-only | 95.2 | 32.66 | Same bundle | 286.66 |
| Nginx HTTP/1.1, HTTPS and HTTP/3 | 11.2 | 15.19 | Nginx core, base and filesystem RPMs | 2.08 |
| PHP-FPM component | 33.5 | 57.42 | PHP-FPM and PHP common RPMs | 24.37 |
| Apache | 17.4 | 8.36 | Apache core, base and filesystem RPMs | 4.52 |
| Persistent Node HTTP | 48.8 | 61.72 | Tested bundled Node launcher and binary | 121.01 |
| System Node package reference | — | — | Fedora Node and Node libraries RPMs | 78.41 |

The first startup of each process is recorded separately, followed by three restart probes. The final launch stays up for the main loopback trials. RPM installed sizes exclude system dependencies used by several packages. The full QCS bundle includes about 35.51 MiB of frozen server files, 121.01 MiB of Node, 65.94 MiB of PHP, 62.60 MiB of runtime shared libraries, and other files. The total allocated footprint is **287.12 MiB**. The bundled Node row excludes shared runtime libraries already counted in the QCS bundle.

## Sequential gallery retrieval

The larger gallery served eight objects totaling **443,096 bytes**, including three distinct 480×300 PNGs. The measured operation is document plus assets on one established connection. Across the eight endpoints, **1,728 of 1,728 measured object responses** verified.

| Endpoint | Page response and verification P50 (ms) | Page P95 (ms) |
|---|---:|---:|
| QCS with handlers | 228.25 | 256.91 |
| QCS static-only | 231.24 | 250.14 |
| Nginx HTTP/1.1 | 1.25 | 1.29 |
| Nginx HTTPS | 1.42 | 1.81 |
| Nginx HTTP/3 | 3.13 | 3.82 |
| Nginx with FPM configured | 1.11 | 1.37 |
| Apache HTTP/1.1 | 1.49 | 1.71 |
| Node HTTP/1.1 | 2.93 | 3.62 |

The first gallery pilot scheduled 105 objects per association after counting the primer, warmups and ten measured pages. Each QCS variant recorded one drain-related error per trial, for six errors total. The corrected comparison uses nine measured pages per trial for every endpoint, budgeting 97 objects including priming and warmups. [Gallery CSV](results/gallery.csv) · [Drain pilot raw records](results/gallery-budget-pilot/trials.jsonl.gz)

## Sustained sequential retrieval

Three 5-second trials per endpoint verified **637,850 requests** with zero failures. The QCS client rotated after 90 attempts on an association, including the initial warmup requests. Its nine planned rollovers are included in the rate. The Nginx and Apache clients opened replacement connections when each server reached its keep-alive request limit. Node reused its connection throughout each separate trial.

| Endpoint | Verified requests | Median req/s | Response P50 / P95 / P99 (ms) | Server CPU (% of one core) | Average RSS (MiB) |
|---|---:|---:|---:|---:|---:|
| QCS | 915 | 61.2 | 5.189 / 6.201 / 6.971 | 24.5 | 34.7 |
| Nginx HTTP/1.1 | 165,332 | 11,034 | 0.065 / 0.091 / 0.125 | 26.2 | 20.5 |
| Nginx HTTPS | 143,133 | 9,557 | 0.076 / 0.108 / 0.143 | 27.2 | 20.5 |
| Nginx HTTP/3 | 113,846 | 7,579 | 0.099 / 0.133 / 0.176 | 30.0 | 20.5 |
| Apache HTTP/1.1 | 115,577 | 7,701 | 0.105 / 0.139 / 0.178 | 49.8 | 9.1 |
| Node HTTP/1.1 | 99,047 | 6,641 | 0.123 / 0.169 / 0.227 | 81.0 | 101.4 |

[Full sustained metrics](results/sustained.csv) · [Per-request latency arrays and trial counters](results/sustained/trials.jsonl.gz)

## Network impairment and recovery

The runner uses a private Linux network namespace on the same Fedora host. The loopback baseline uses its default 65,536-byte MTU. The impairment runs use a 1,500-byte MTU and disable TSO, GSO and GRO in the private namespace so netem sees smaller packets. Netem applies half the configured RTT to each packet on the same loopback egress path. That path also applies independent randomized loss in both directions, a 10,000-packet queue limit and a shared rate cap where requested. Each traffic-control configuration and its post-trial counters are retained. Counters are cumulative when the qdisc retains its handle. These conditions model endpoint RTT, packet loss and a shared bottleneck over one kernel, with no separate hops or NIC.

The impairment matrix covers all five RTTs crossed with all four loss rates for reused and fresh JSON, plus reused 64 KiB at zero loss. The bandwidth sweep uses 1 MiB transfers at 25 ms RTT, zero configured loss, and 10, 50 and 100 Mbit/s. The recovery case interrupts an established JSON connection with a 250 ms, 100% loss period at 50 ms RTT, then probes the same client and an explicit new client. Every cell has three trials. Impairment request deadlines are 3 seconds for JSON, 64 KiB and recovery, and 12 seconds for the bandwidth sweep. QCS uses separate deadlines for carrier establishment and the request. Reference curl uses one absolute deadline per transfer. Recovery under impaired routes includes the implementation's native retransmission, handshaking and timeout policies.

At zero configured loss, the median JSON response follows about three RTTs on an established QCS association and nine RTTs on a fresh QCS connection. Established HTTPS and HTTP/3 follow one RTT. Fresh HTTPS follows about three RTTs and fresh HTTP/3 about two, with resumption disabled throughout. QLS6 crypto-ready time alone rises from about **69 ms** at 10 ms RTT to **833 ms** at 200 ms RTT. The four-RTT slope matches the cookie exchange, offer and server proof, client authentication and confirmation, and encrypted OPEN/READY visible in Quantum Leap 6.2.3.

| RTT (ms) | QCS reused / fresh P50 (ms) | HTTPS reused / fresh P50 (ms) | HTTP/3 reused / fresh P50 (ms) |
|---:|---:|---:|---:|
| 10 | 34.88 / 125.26 | 10.34 / 32.15 | 10.27 / 22.70 |
| 25 | 79.29 / 257.59 | 25.38 / 77.22 | 25.30 / 52.72 |
| 50 | 154.40 / 484.31 | 50.40 / 152.51 | 50.31 / 102.87 |
| 100 | 306.27 / 941.23 | 101.06 / 303.31 | 100.61 / 203.92 |
| 200 | 606.30 / 1,839.91 | 200.69 / 603.63 | 201.50 / 403.80 |

The short-request matrix reuses one deterministic netem seed per trial index. Its 0.1% configuration produced no recorded packet drops in the short cohorts, so those cells represent the configured condition with zero observed loss. The larger loss-check transfers use a distinct seed for every trial cell to exercise actual low-rate drops. At 100 ms RTT and 3% configured loss, QCS fresh JSON response P95 reached **2,949 ms** across six attempts, versus **943 ms** at zero loss. In the same 3% cohort HTTPS P95 was **303 ms** and HTTP/3 P95 was **393 ms**. The tail has few samples and the detailed response records retain the timing of each one.

![Network response latency by RTT and reuse](results/network-rtt.svg)

![Rate-limited goodput and fresh JSON latency by loss](results/network-rate-loss.svg)

| Rate cap (Mbit/s) | QCS (MiB/s) | Nginx HTTP/1.1 (MiB/s) | HTTPS (MiB/s) | HTTP/3 (MiB/s) | Apache (MiB/s) | Node HTTP (MiB/s) |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 0.662 | 0.999 | 0.969 | 0.905 | 0.990 | 0.971 |
| 50 | 0.819 | 3.551 | 3.811 | 2.241 | 3.876 | 3.516 |
| 100 | 1.428 | 6.141 | 5.744 | 2.263 | 5.725 | 5.729 |

The main impairment matrix verified **2,250 of 2,250 measured requests** across **882 trials**, plus all priming exchanges. The 3% short-request cohorts recorded 350 packet drops. All six endpoints verified all three interrupted responses and all recovery probes. The original connection stayed usable for each same-client probe, with zero new connections. The controller waited 250 ms between commands. Its recorded restoration timestamps include traffic-control invocation and scheduling overhead.

| Recovery at 50 ms RTT | Interrupted response P50 (ms) | Same connection P50 (ms) | Explicit new connection P50 (ms) |
|---|---:|---:|---:|
| QCS | 756.8 | 157.9 | 485.5 |
| Nginx HTTP/1.1 | 562.6 | 50.4 | 100.5 |
| Nginx HTTPS | 560.8 | 50.5 | 153.5 |
| Nginx HTTP/3 | 535.1 | 50.7 | 106.0 |
| Apache HTTP/1.1 | 558.4 | 50.5 | 100.8 |
| Node HTTP/1.1 | 563.8 | 50.7 | 101.0 |

### Independent bulk-loss check

All **216 measured** 1 MiB requests verified. The tc counters recorded actual drops at every nonzero setting. The realized drop percentages are pooled across endpoints and include priming, teardown and protocol traffic dequeued between counter snapshots.

| Configured loss | Dropped packets | Observed loss | QCS (MiB/s) | HTTPS (MiB/s) | HTTP/3 (MiB/s) |
|---:|---:|---:|---:|---:|---:|
| 0% | 0 | 0% | 1.369 | 10.549 | 2.245 |
| 0.1% | 39 | 0.055% | 0.793 | 11.572 | 1.136 |
| 1% | 586 | 0.799% | 0.414 | 6.226 | 0.405 |
| 3% | 1,938 | 2.474% | 0.213 | 0.572 | 0.246 |

At the 1% setting, QCS and HTTP/3 had similar bulk goodput. QCS’s trial rates ranged from **0.347 to 0.488 MiB/s** and HTTP/3’s from **0.366 to 0.421 MiB/s**. The overlapping ranges make the small difference in median inconclusive. The HTTPS 0.1% median also sits within the variation of the two low-loss cohorts.

![Verified goodput for 1 MiB downloads under independently seeded loss](results/network-bulk-loss.svg)

[Bulk-loss metrics](results/bulk-loss.csv) · [Observed netem drops](results/bulk-loss-drops.json)

## Bottleneck attribution

**Application startup.** Twenty measured direct launches per probe, after three warmups, isolate the frozen process wrapper and the runtimes. These process timings include initial application execution and output collection where applicable.

| Probe | Median (ms) | P95 (ms) |
|---|---:|---:|
| Execute `true` | 0.79 | 0.89 |
| QCS worker wrapper, then `true` | 58.22 | 66.22 |
| Bundled PHP-CGI running the benchmark script | 20.47 | 22.03 |
| QCS worker wrapper, then the same PHP-CGI command | 78.08 | 88.99 |
| Bundled Node running an empty program | 24.81 | 29.06 |
| Bundled Node worker running the benchmark application | 55.45 | 60.49 |
| QCS worker wrapper, then the same Node worker | 111.46 | 118.37 |

The frozen wrapper adds about **56–58 ms** to these direct runtime probes. The fresh HTTP gateway keeps process startup in the workload and avoids this wrapper, while persistent FPM and Node amortize runtime initialization. These independently sampled medians show the relative costs and are unsuitable for exact additive decomposition.

**Cryptographic handshake versus protocol flights.** Separate Nginx negotiation probes logged TLS 1.3 with `TLS_AES_256_GCM_SHA384` and hybrid `X25519MLKEM768` for both HTTPS and HTTP/3. QLS6 suite 2 uses its own X25519 plus ML-KEM-768 key exchange, pinned ML-DSA-65 peer proofs and AES-GCM records. The authentication models differ. The 4-RTT slope in QLS6 crypto-ready time, plus the 1 ms per-fragment pacing visible in the transport source, explains why hybrid key exchange by itself is insufficient to explain the end-to-end gap.

**Bulk transport.** The matching source server delivered and verified five 8 MiB responses under a process-CPU cProfile timer. The profiler attributed **51.99 of 52.64 CPU seconds** cumulatively to QLS6 `poll`. Its timer scans, frame selection, feedback processing, Python ownership checks and per-packet socket work dominated the call profile. QLS6 `_timer` evaluated a pending-record generator more than **3.3 million** times across the five responses. Direct AES-GCM encrypt/decrypt calls visible to cProfile accounted for **0.51 CPU seconds** combined. `Site._read`, including the filesystem read and content digest, accounted for **0.092 CPU seconds** cumulatively. This profile magnifies highly frequented small Python functions. The frozen-server rerun paired stack sampling with an unprofiled client. All six 8 MiB downloads completed in **1.50–1.66 seconds**, and **745 of 761** active server stack samples included QLS6 session code. QLH1 also buffers and hashes the response before transmission, which helps explain the first-byte cost as the file grows. The packet path and timer bookkeeping dominate completion time for these warm files.

**Small responses.** The client performs a 1 ms pending-control poll before sending a reused request. Its receipt path then calls the QLS6 event pump in 10 ms slices, while feedback may clear queued records without producing an application event. The loopback difference between verified completion and client return is consistent with this delay. Across an impaired link, QLH1 gates response data on the client’s BODY_READY, adding a trip to the response path. The QCS request and receipt flights explain the growth in reused timings even when PHP and Node are disabled.

**Profiling fidelity.** The first instrumented frozen 8 MiB request reached the 12-second request deadline under simultaneous client call profiling and server stack sampling. That failed diagnostic is retained. The five 8 MiB source-server profiling requests completed in 10.5–11.1 seconds under call profiling. These numbers quantify the probe's timing distortion. The baseline remains the unprofiled 15-request 8 MiB cohort. py-spy also logged sampling errors around PHP and Node worker replacement. The runtime-launch comparison uses separate verified subprocess measurements.

[Frozen bulk stacks](results/profile-bulk-rerun/qcs-8mib-server.stacks) · [Source and client CPU profiles](results/profile/cpu-summary.json) · [Runtime startup CSV](results/runtime-startup.csv)

## Prioritized optimization work

1. **Wake the QLH1 client on transport send progress.** The loopback JSON client-call median exceeds verified response time by about 10.7 ms. `Client._receipt` polls in 10 ms slices, and a QLS6 feedback record can clear pending state without emitting an event that ends a poll. Add an explicit carrier progress notification or a deadline-aware pending-drain primitive. Preserve authenticated receipts, bounded cleanup and the distinction between verified completion and delivery uncertainty. Benchmark the verified-response and client-return clocks separately again.
2. **Reduce per-record cost in the QLS6 large-transfer path.** The 8 MiB response kept most of a core busy for about 1.47 seconds per verified response on loopback. Measure a cached next-retransmission deadline, batched socket I/O, and cheaper frame construction and feedback processing. Keep the existing AEAD, sequence validation, replay accounting, receive budgets and congestion recovery. Sweep stream credit and pacing independently on the bandwidth-delay grid. The 256 KiB stream credit is especially relevant when RTT grows.
3. **Amortize the application launcher.** Retain fresh PHP-CGI and Node modes and add a bounded persistent worker option with explicit cancellation, isolation, environment controls and worker replacement. Use the same bundled runtimes for the next paired comparison. Measure the frozen launcher separately from runtime initialization, handler execution and protocol time.
4. **Shorten safe setup and response sequencing.** The pinned handshake includes cookie, proof and OPEN/READY exchanges, and the QLH1 setup adds HELLO/WELCOME. A nonempty response waits for BODY_READY before sending DATA. The measured RTT slopes motivate reviewing which authenticated acknowledgments can be combined in a future protocol revision. Track latency and recovery with the same suite, peer pins, replay protections, amplification controls and request dispatch guarantees.
5. **Avoid repeated whole-file work on immutable content.** `Site._read` reads and hashes the full file before evaluating an ETag or selecting a range. Evaluate a descriptor-safe snapshot and freshness cache tied to inode, size and mutation times. Use the validated snapshot for ranges and body streaming. Preserve the authenticated body commitment and the current changed-during-read handling. Test conditional requests on multi-megabyte files to measure this independently of the QLS6 bulk path.

## Reproduction

Run from the QLHttp-Server repository root on Fedora with a QCS 0.2.0 bundle, `nginx` with HTTP/3, HTTP/3-capable Fedora libcurl and its development headers, GCC, Apache, PHP-FPM, OpenSSL, Python 3, Git, iproute, iproute-tc, ethtool and passwordless sudo for temporary namespace setup. The application processes run as the invoking user. The namespace is torn down on exit. Use an unused results directory for each run. Profiling additionally needs permission for py-spy to attach to the process launched by the harness.

```bash
python3 -m venv /tmp/qcs-bench-venv
/tmp/qcs-bench-venv/bin/pip install -r benchmark/requirements.txt
bundle=/absolute/path/to/quantum-content-server-0.2.0-linux-x86_64
results=/tmp/qcs-results
bench_python=/tmp/qcs-bench-venv/bin/python

benchmark/ns-run.sh "$bench_python" benchmark/run.py --bundle "$bundle" --out "$results/loopback"
benchmark/ns-run.sh "$bench_python" benchmark/run.py --bundle "$bundle" --out "$results/network" --phase network
benchmark/ns-run.sh "$bench_python" benchmark/diagnose.py --bundle "$bundle" --out "$results/profile"
benchmark/ns-run.sh "$bench_python" benchmark/sustain.py --bundle "$bundle" --out "$results/sustained"
benchmark/ns-run.sh "$bench_python" benchmark/run.py --bundle "$bundle" --out "$results/gallery" --gallery
benchmark/ns-run.sh "$bench_python" benchmark/run.py --bundle "$bundle" --out "$results/bulk-loss" --phase network --loss-check
benchmark/ns-run.sh "$bench_python" benchmark/diagnose.py --bundle "$bundle" --out "$results/profile-bulk-rerun" --bulk-rerun
"$bench_python" benchmark/validate.py "$results" > "$results/validation.json"
"$bench_python" benchmark/profile_summary.py "$results/profile" > "$results/profile/cpu-summary.json"
"$bench_python" benchmark/profile_summary.py "$results/profile-bulk-rerun" > "$results/profile-bulk-rerun/cpu-summary.json"
"$bench_python" benchmark/summarize.py "$results"
```

The raw JSONL may be stored as gzip without changing its schema. The harness supports `--smoke`, `--endpoints`, explicit trial counts and custom deadlines. `config.json` contains generated deployment configuration with temporary paths. `metadata.json` captures detected software, CPU and memory, the run command, self-test output and bundle hashes. The runtime profiling and fixed-duration run produce separate machine-readable artifacts.

## Limitations

The benchmark characterizes one machine and one active request. Warm page cache and no physical link favor fast local I/O, and sub-millisecond reference timings include host scheduling and Python callback overhead. The fixed-duration run gives a short steady-rate observation with association turnover. Tests used small purpose-built applications and a verified form parser workload. They give no WordPress, database, TLS-resumption, browser-rendering, LAN or WAN capacity estimate. The network tests use a seeded independent loss model with small cohorts, and recovery figures characterize the specified outage pattern. A stack trace shows where time was sampled, and time in a Python caller can include time waiting in a system or native-library call. Use the CPU and wall-time distinctions when interpreting it.

The benchmark code and results are covered by the repository’s CPAL-1.0 license. [License](../LICENSE) · [Attribution](../ATTRIBUTION.md)
