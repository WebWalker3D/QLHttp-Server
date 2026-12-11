# SPDX-License-Identifier: CPAL-1.0
"""Pair accepted summary rows with the immutable baseline."""
import argparse
import csv
from pathlib import Path


KEY = ("endpoint", "workload", "mode", "rtt_ms", "loss_percent", "rate_mbit", "outage")
METRICS = ("verified", "errors", "setup_failures", "requests_s", "goodput_mib_s", "ttfb_p50_ms",
           "response_p50_ms", "response_p95_ms", "response_p99_ms", "client_call_p50_ms",
           "cpu_ms_per_verified", "avg_rss_mib", "highest_rss_mib", "tx_bytes_per_verified")


def load(path, endpoints):
    with path.open(newline="") as handle:
        return {
            tuple(row[k] for k in KEY): row
            for row in csv.DictReader(handle)
            if row["endpoint"] in endpoints
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--endpoints", nargs="+", choices=("qcs", "qcs-static"), default=("qcs", "qcs-static"))
    args = parser.parse_args()
    out = args.candidate / "comparison.csv"
    with out.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("phase", *KEY, "metric", "baseline", "candidate", "change_percent"))
        for phase in ("loopback", "network", "gallery", "bulk-loss"):
            old = load(args.baseline / f"{phase}.csv", args.endpoints)
            new = load(args.candidate / f"{phase}.csv", args.endpoints)
            if old.keys() != new.keys():
                raise ValueError(f"{phase} cohort keys differ")
            for key, baseline in old.items():
                for metric in METRICS:
                    a, b = baseline.get(metric, ""), new[key].get(metric, "")
                    change = (float(b) / float(a) - 1) * 100 if a and b and float(a) else ""
                    writer.writerow((phase, *key, metric, a, b, change))


if __name__ == "__main__":
    main()
