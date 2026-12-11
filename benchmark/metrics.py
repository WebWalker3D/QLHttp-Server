# SPDX-License-Identifier: CPAL-1.0
from pathlib import Path
import os
from threading import Event, Thread
from time import monotonic

TICKS = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")


def network():
    for line in Path("/proc/net/dev").read_text().splitlines():
        if line.strip().startswith("lo:"):
            return int(line.split(":", 1)[1].split()[8])
    raise RuntimeError("loopback interface is missing")


def proc_tree(roots):
    cpu, rss = 0, 0
    pending = list(roots)
    seen = set()
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        base = Path(f"/proc/{pid}")
        try:
            for children in (base / "task").glob("*/children"):
                try:
                    pending.extend(map(int, children.read_text().split()))
                except (FileNotFoundError, ProcessLookupError):
                    pass
            fields = (base / "stat").read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        # Own utime/stime and accounted CPU of already reaped descendants.
        cpu += sum(map(int, fields[11:15]))
        rss += int(fields[21]) * PAGE
    return cpu / TICKS, rss


class Sample:
    def __init__(self, pids):
        self.pids = pids
        self.done = Event()
        self.samples = []
        self.thread = Thread(target=self.collect, daemon=True)

    def collect(self):
        while not self.done.wait(.015):
            self.samples.append(proc_tree(self.pids)[1])

    def __enter__(self):
        self.cpu, self.initial = proc_tree(self.pids)
        self.wire = network()
        self.start = monotonic()
        self.thread.start()
        return self

    def __exit__(self, *_):
        duration = monotonic() - self.start
        self.done.set()
        self.thread.join()
        cpu, final_rss = proc_tree(self.pids)
        self.samples.extend([self.initial, final_rss])
        elapsed_cpu = max(0, cpu - self.cpu)
        self.result = dict(window_s=duration, cpu_s=elapsed_cpu, cpu_percent_one_core=100 * elapsed_cpu / duration,
                           rss_start=self.initial, rss_average=sum(self.samples) / len(self.samples),
                           rss_peak=max(self.samples), rss_samples=len(self.samples),
                           loopback_tx_bytes=network() - self.wire)
