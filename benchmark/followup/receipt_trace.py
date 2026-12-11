# SPDX-License-Identifier: CPAL-1.0
"""Recheck the 200 ms, zero configured loss, reused 64 KiB cell."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic
from types import SimpleNamespace



def recorder(events):
    start = monotonic()

    def instrument(cls, method, *, boundaries=False, state=False):
        original = getattr(cls, method)

        def observed(self, *args, **kwargs):
            if boundaries:
                events.append([monotonic() - start, method, "start"])
            try:
                return original(self, *args, **kwargs)
            finally:
                if len(events) < 30000:
                    snapshot = self.stats if state else None
                    events.append([monotonic() - start, method, "finish", snapshot])

        setattr(cls, method, observed)

    return instrument



def trace_write_timeouts(events):
    from quantum_leap import transport

    write = transport._write

    def observed(sock, address, data, end):
        try:
            return write(sock, address, data, end)
        except TimeoutError:
            events.append([monotonic(), "write-timeout", "finish",
                           {"past_deadline": monotonic() >= end, "datagram_length": len(data),
                            "caller": sys._getframe(1).f_code.co_name}])
            raise

    transport._write = observed


def trace_server(config, output):
    from qcs.cli import main
    from quantum_leap.session import Connection
    import signal

    events = []
    instrument = recorder(events)
    instrument(Connection, "_acknowledge", state=True)
    instrument(Connection, "_timeout", state=True)
    instrument(Connection, "_fast_loss", state=True)
    trace_write_timeouts(events)

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        main(["serve", "--config", config])
    finally:
        Path(output).write_text(json.dumps(events) + "\n")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--label", required=True)
    parser.add_argument("--rtt", type=int, default=200)
    parser.add_argument("--loss", type=float, default=0)
    parser.add_argument("--outage", action="store_true")
    parser.add_argument("--no-trace", action="store_true")
    parser.add_argument("--source-server", action="store_true")
    parser.add_argument("--legacy-receipt", action="store_true")
    parser.add_argument("--trial", required=True, type=int)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke using benchmark/ns-run.sh")
    sys.path.insert(0, str(args.checkout.resolve() / "benchmark"))
    from deploy import Deployment, run
    from run import ENDPOINTS, Network, benchmark_trial

    from qcs.client import Client
    from quantum_leap.session import Connection

    events = []
    instrument = recorder(events)

    if args.legacy_receipt:
        original_receipt = Client._receipt

        def legacy_receipt(self, *args):
            self._flush_receipt = False
            return original_receipt(self, *args)

        Client._receipt = legacy_receipt
    if not args.no_trace:
        trace_write_timeouts(events)
        instrument(Client, "request", boundaries=True)
        instrument(Client, "_receipt", boundaries=True)
        instrument(Connection, "_acknowledge", state=True)
        instrument(Connection, "_apply_frame")
        instrument(Connection, "_timeout", state=True)
        instrument(Connection, "poll_until_flushed", boundaries=True)

    run("sudo", "-n", "ip", "link", "set", "dev", "lo", "mtu", "1500")
    run("sudo", "-n", "ethtool", "-K", "lo", "tso", "off", "gso", "off", "gro", "off")
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="qcs-network-recheck-") as work:
        dep = Deployment(Path(work), args.bundle.resolve(), args.out)
        dep.prepare()
        try:
            command, ready = dep.commands()["qcs"]
            if args.source_server and args.no_trace:
                command = [sys.executable, "-m", "qcs", "serve", "--config", dep.qcs_dir / "server.toml"]
            elif args.source_server:
                command = [sys.executable, str(Path(__file__).resolve()), "server",
                           str(dep.qcs_dir / "server.toml"), str(args.out / "server-events.json")]
            pid = dep.launch("qcs", command, ready)
            network = Network(args.rtt, args.loss, outage=args.outage)
            network.apply(46321 + args.trial)
            endpoint = next(ep for ep in ENDPOINTS if ep.name == "qcs")
            udp_before = Path("/proc/net/snmp").read_text().split("Udp: ")[-2:]
            row = benchmark_trial(endpoint, dep, [pid], "recovery" if args.outage else "64k.bin", False,
                                  network, args.trial,
                                  SimpleNamespace(timeout=12, network_timeout=3, smoke=False, seed=46321))
            row["variant"] = args.label
            row["udp_before"] = udp_before
            row["udp_after"] = Path("/proc/net/snmp").read_text().split("Udp: ")[-2:]
            row["qdisc"] = json.loads(run("tc", "-s", "-j", "qdisc", "show", "dev", "lo"))
            (args.out / "events.json").write_text(json.dumps(events) + "\n")
            print(json.dumps(row), flush=True)
        finally:
            dep.stop()


if __name__ == "__main__":
    if sys.argv[1:2] == ["server"]:
        trace_server(*sys.argv[2:])
    else:
        main()
