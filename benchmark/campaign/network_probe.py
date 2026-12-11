# SPDX-License-Identifier: CPAL-1.0
"""Recheck an individual cell from the network matrix."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic
from types import SimpleNamespace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--label", required=True)
    parser.add_argument("--trial", required=True, type=int)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--rtt-ms", type=int, default=200)
    parser.add_argument("--loss-percent", type=float, default=0)
    parser.add_argument("--workload", default="64k.bin")
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--seed", type=int, default=46321)
    parser.add_argument("--network-timeout", type=float, default=3)
    parser.add_argument("--trace-handshake", action="store_true")
    parser.add_argument("--server-source", type=Path)
    parser.add_argument("--transport-source", type=Path)
    args = parser.parse_args()
    if bool(args.server_source) != bool(args.transport_source):
        parser.error("--server-source and --transport-source must be supplied together")
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke using benchmark/ns-run.sh")
    sys.path.insert(0, str(args.checkout.resolve() / "benchmark"))
    from deploy import Deployment, log_ready, run
    from run import ENDPOINTS, Network, benchmark_trial

    run("sudo", "-n", "ip", "link", "set", "dev", "lo", "mtu", "1500")
    run("sudo", "-n", "ethtool", "-K", "lo", "tso", "off", "gso", "off", "gro", "off")
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="qcs-network-recheck-") as work:
        dep = Deployment(Path(work), args.bundle.resolve(), args.out)
        dep.prepare()
        try:
            command, ready = dep.commands()["qcs"]
            if args.server_source:
                sources = os.pathsep.join(map(str, (args.server_source.resolve(), args.transport_source.resolve())))
                command = ["env", f"PYTHONPATH={sources}", sys.executable, "-m", "qcs", "serve",
                           "--config", dep.qcs_dir / "server.toml"]
                ready = log_ready('"listening"')
            pid = dep.launch("qcs", command, ready)
            network = Network(args.rtt_ms, args.loss_percent)
            network.apply(args.seed + args.trial)
            endpoint = next(ep for ep in ENDPOINTS if ep.name == "qcs")
            options = SimpleNamespace(timeout=12, network_timeout=args.network_timeout,
                                      smoke=False, seed=args.seed)
            if args.trace_handshake:
                from unittest.mock import patch
                from quantum_leap import transport, wire

                trace = []
                send = transport.flight
                exchange = transport.exchange
                start = monotonic()

                def record_flight(sock, address, packets, end):
                    record = dict(timestamp_s=monotonic() - start, remaining_s=end - monotonic())
                    trace.append(record)
                    try:
                        return send(sock, address, packets, end)
                    except TimeoutError:
                        record["timed_out"] = True
                        raise

                def record_exchange(sock, address, sid, outgoing, accept, end, collector=None, *, suite=1, **options):
                    kind, _, _ = wire.parse(outgoing[0], suite)
                    stage = dict(kind=kind, timestamp_s=monotonic() - start)
                    trace.append(stage)
                    try:
                        return exchange(sock, address, sid, outgoing, accept, end, collector, suite=suite, **options)
                    finally:
                        stage["elapsed_s"] = monotonic() - start - stage["timestamp_s"]

                with patch.object(transport, "flight", record_flight), patch.object(transport, "exchange", record_exchange):
                    row = benchmark_trial(endpoint, dep, [pid], args.workload, args.fresh, network, args.trial, options)
                row["handshake_trace"] = trace
            else:
                row = benchmark_trial(endpoint, dep, [pid], args.workload, args.fresh, network, args.trial, options)
            row["variant"] = args.label
            row["qdisc"] = json.loads(run("tc", "-s", "-j", "qdisc", "show", "dev", "lo"))
            print(json.dumps(row), flush=True)
        finally:
            dep.stop()


if __name__ == "__main__":
    main()
