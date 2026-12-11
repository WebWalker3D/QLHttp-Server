# SPDX-License-Identifier: CPAL-1.0
"""Isolated 1 MiB pacing and credit experiments using the existing QCS fixtures."""
import argparse
from collections import Counter
import inspect
import json
import os
from pathlib import Path
import random
import signal
import sys
import tempfile
from time import monotonic
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy import Deployment, log_ready, run
from run import ENDPOINTS, Network, benchmark_trial
from quantum_leap import session
from qcs.cli import main as qcs_main


def controls(mode):
    if mode == "pace":
        session.Connection._rate = property(
            lambda conn: conn._cwnd / max(.0005, conn._srtt if conn._srtt is not None else .1))
    elif mode == "credit":
        # Both test peers use the same lower local bound. The shipped limit stays 256 KiB.
        session.STREAM_CREDIT //= 2


def server(config, mode, trace, output):
    controls(mode)
    counts = Counter()
    seconds = Counter()
    if trace:
        conn = session.Connection
        source, start = inspect.getsourcelines(conn._send_one)
        needles = {"if cost > self._cwnd - self._flight:": "cwnd",
                   "if cost > self._tokens:": "pacing",
                   "if frame is None:": "credit_or_idle"}
        lines = {start + offset + 1: needles[line.strip()] for offset, line in enumerate(source)
                 if line.strip() in needles}
        current = "none"
        read = session.t.read_packet

        def trace_send(frame, event, _):
            nonlocal current
            if event == "line" and frame.f_lineno in lines:
                current = lines[frame.f_lineno]
                if current == "credit_or_idle":
                    link = frame.f_locals["self"]
                    available = session.CONNECTION_CREDIT + link._peer_consumed - link._sent_bytes
                    queued = [s for s in link._streams.values() if s.queue and (not s.local or s.open_acked)]
                    if any(len(s.queue[0]) > available for s in queued):
                        current = "connection_credit"
                    elif any(len(s.queue[0]) > session.STREAM_CREDIT + s.tx_consumed - s.tx_dispatched
                             for s in queued):
                        current = "stream_credit"
                counts[current] += 1
            return trace_send

        def dispatch(frame, event, _):
            nonlocal current
            if event == "call" and frame.f_code is conn._send_one.__code__:
                current = "none"
                return trace_send
            return None

        def observe_read(*args, **kwargs):
            before = monotonic()
            try:
                return read(*args, **kwargs)
            finally:
                if kwargs.get("soft") and not kwargs.get("poll"):
                    seconds[current] += monotonic() - before

        session.t.read_packet = observe_read
        sys.settrace(dispatch)

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        qcs_main(["serve", "--config", config])
    finally:
        sys.settrace(None)
        Path(output).write_text(json.dumps(dict(branch_counts=counts, blocking_read_seconds=seconds)) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke through benchmark/ns-run.sh")
    run("sudo", "-n", "ip", "link", "set", "dev", "lo", "mtu", "1500")
    run("sudo", "-n", "ethtool", "-K", "lo", "tso", "off", "gso", "off", "gro", "off")
    args.out.mkdir(parents=True)
    endpoint = next(ep for ep in ENDPOINTS if ep.name == "qcs")
    options = SimpleNamespace(timeout=12, network_timeout=3, smoke=False, seed=46321)
    jobs = [(rtt, mode, trial, False) for rtt in (0, 25) for trial in (1, 2, 3)
            for mode in ("control", "pace", "credit")]
    jobs.extend((rtt, "control", 1, True) for rtt in (0, 25))
    random.Random(46321).shuffle(jobs)
    original_rate = session.Connection._rate
    original_credit = session.STREAM_CREDIT
    for rtt, mode, trial, trace in jobs:
        label = f"{rtt}-{mode}-{trial}" + ("-trace" if trace else "")
        output = args.out / label
        output.mkdir()
        with tempfile.TemporaryDirectory(prefix="qcs-pressure-") as tmp:
            dep = Deployment(Path(tmp), args.bundle.resolve(), output)
            dep.prepare()
            metrics = output / "pressure.json"
            command = [sys.executable, str(Path(__file__).resolve()), "server", str(dep.qcs_dir / "server.toml"),
                       mode, str(int(trace)), str(metrics)]
            pid = dep.launch("qcs", command, log_ready('"listening"'))
            try:
                controls(mode)
                network = Network(rtt, 0)
                network.apply(options.seed + trial)
                row = benchmark_trial(endpoint, dep, [pid], "1024k.bin", False, network, trial, options)
            finally:
                session.Connection._rate = original_rate
                session.STREAM_CREDIT = original_credit
                dep.stop()
            print(json.dumps(dict(mode=mode, traced=trace, trial_result=row)), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["server"]:
        _, _, config, mode, trace, output = sys.argv
        server(config, mode, trace == "1", output)
    else:
        main()
