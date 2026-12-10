# QCS QLH1 implementation profile

QCS implements the bounded RAW subset of the [Quantum Leap QLH1 draft](https://github.com/WebWalker3D/Quantum-Leap/blob/151ffb7e9549465cb1704d0283c59fc696da2432/docs/QLHTTP_DRAFT.md). The transport is pinned to **Quantum Leap 6.2.3**. The QCS configuration defaults to hybrid **X25519 + ML-KEM-768, suite 2**, with the configured ML-DSA-65 identities and peer pin. Suite 1 is available only by explicit configuration at both endpoints; there is no cryptographic downgrade negotiation.

This is a QCS implementation contract. It does **not** freeze the upstream QLH1 draft, provide an independent Rust implementation, or register a browser scheme. QCS and its client must agree on authority, service, scope and configured limits exactly. Selecting different numerical limits in WELCOME remains a future extension of this implementation; unsupported offers fail closed.

## Implemented wire behavior

| Area | QCS behavior |
|---|---|
| Setup | One HELLO and WELCOME on client stream 1; authority/service/scope and exact limits bound by SHA-256. Five-second setup deadline. |
| Exchanges | One request and one response per odd stream 3–255; no stream or exchange-ID reuse; up to 127 lifetime exchanges. |
| Bodies | Known-length RAW only, with SHA-256 in HEAD and END; 65,536-byte DATA frames except the final remainder; END followed by FIN. Default 8 MiB, maximum 16 MiB, each direction. |
| Admission | Configured active-exchange limit, including incomplete HEADs; conservative reservations within an 80 MiB application-body budget before BODY_READY. |
| Uploads | Client waits for matching request BODY_READY, then transmits bounded DATA and END. Server verifies the complete body, END and FIN before dispatch. |
| Responses | Server waits for matching response BODY_READY when the body is nonempty. Client releases response bytes only after hash, END and FIN verification. |
| Receipts | Client queues RECEIVED binding request and response HEADs. Server validates correlated receipts. Receipt or cleanup loss does not revoke a response the client already verified. |
| Cancellation | Validated CANCEL/CANCEL_RESULT, including a bounded tombstone when cancellation overtakes OPEN or a partial HEAD. No dispatch occurs after an accepted pre-dispatch cancellation. |
| Errors | Correlated ERROR for busy/body-budget rejection, deadline expiry and body mismatch. Invalid framing or inconsistent controls terminate the association. A response parse failure never proves the request had no effects. |
| Drain | Server sends DRAIN once its configured request limit has been admitted; the client stops opening further exchanges. Queued response bytes receive the configured session cleanup budget, rather than a fixed one-second flush. |
| Deadlines | Five-second complete-HEAD deadline from OPEN, then an absolute request deadline capped by the profile (maximum 300 seconds). Partial traffic does not refresh it. |
| Backpressure | The client/server retain the same exchange and retry an unsent frame when QLS6 reports a full queue. They never replay a request to work around queue pressure. |

The Python `Client` supports repeated **sequential** requests on a single session. The server can keep several bounded incoming exchanges in flight, but handler dispatch is synchronous. PHP, CGI and Node adapters enforce their own process deadlines. A network cancellation cannot interrupt a callback while it is executing or undo effects it already caused. This is not a concurrent worker pool or a multi-client public listener.

The body budget covers conservative application-owned request/response copies and frame preparation. It excludes QLS6's separate queues, Python allocator overhead, handler-created objects and interpreter processes. It is not a process RSS guarantee. Completed request and response bodies are released; only bounded correlation metadata remains for the association lifetime.

## Website metadata

Fields are lowercase ASCII and sorted by **name**, with stable ordering for repeated `set-cookie`. Other duplicate names are rejected. Hop-by-hop connection fields are forbidden. Only `identity` content coding is accepted; compression is not inferred from headers.

`content-length` must be canonical and match the declared body. HEAD and 304 may describe the selected representation while carrying an empty body. Status 204 forbids `content-length`; 204, 205 and 304 never carry body bytes. Both serializers and parsers enforce these rules.

Paths use one strict percent decoding and preserve the original ASCII target for CGI/Node request metadata. Query order and repeated parameters are retained. Hidden files, source-file policy and filesystem traversal controls belong to the site layer. `OPTIONS *` is supported; CONNECT/TRACE receive 405 and unknown methods receive 501. Route adapters decide which remaining methods they support.

## Client API

```python
from qcs.client import Client

client = Client(connection, profile)
status, headers, html = client.request("/", timeout=30)
status, headers, reply = client.request(
    "/submit",
    method="POST",
    body=b"name=example",
    fields=(("content-type", "application/x-www-form-urlencoded"),),
    timeout=30,
)
```

`headers` remains a tuple of pairs so repeated cookies survive. `fetch(...)` is the single-request convenience API. A connection belongs to its creating thread. After a failed exchange, reconnect explicitly; there is no automatic application retry. Remote errors retain their `code` and `disposition` (`0` not dispatched, `1` dispatched, `2` unknown). A timeout, disconnect or reset leaves remote effects unconfirmed.

The client has no automatic cookie jar, response cache, redirect following, cross-origin credentials, pooling or browser-origin policy. Applications must handle those explicitly.

## Still outside this profile

- QSH6 response offers, basis reuse, compression and codecs.
- Numerical-limit negotiation between differently configured peers.
- Independent Rust/Python QLH1 interoperability and an upstream protocol freeze.
- Indefinite streaming, trailers, server push, WebSocket and CONNECT tunnels.
- Public identity admission, shared-listener multi-client routing and Feather `ql://` integration.
- A preemptible concurrent application-worker pool and process sandbox.

The tests cover malformed framing and fields, ordered cookies, body/status contracts, upload verification, canceled and expired requests that never dispatch, memory release, transport backpressure, receipt loss, and real QLS6 loopback exchanges under both cryptographic suites. These are implementation tests, not an external audit or WAN qualification.
