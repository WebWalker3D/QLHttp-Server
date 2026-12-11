# SPDX-License-Identifier: CPAL-1.0
"""Verify coverage and response integrity for the QCS-only qualification."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run import ENDPOINTS
from summarize import load
from validate import validate


def check_requests(path, workload, rtt_ms, losses):
    rows = load(path)
    expected = Counter((rtt_ms, loss, trial) for loss in losses for trial in range(1, 4))
    actual = Counter()
    counts = Counter(trial_rows=len(rows))
    errors = Counter()
    for row in rows:
        network = row["network"]
        if (row["endpoint"], row["workload"], row["mode"]) != ("qcs", workload, "reused"):
            raise ValueError(f"{path}: unexpected endpoint, workload or mode in {row}")
        if network["rate_mbit"] or network["outage"]:
            raise ValueError(f"{path}: unexpected rate or outage in {network}")
        actual[network["rtt_ms"], network["loss_percent"], row["trial"]] += 1
        if row.get("setup_error"):
            counts["setup_failures"] += 1
            errors[row["setup_error"]] += 1
        for operation in row["operations"]:
            for request in operation["requests"]:
                counts["measured_requests"] += 1
                if request["error"]:
                    counts["request_errors"] += 1
                    errors[request["error"]] += 1
                    continue
                for field in ("status", "sha256"):
                    if request[field] != request[f"expected_{field}"]:
                        raise ValueError(f"{path}: invalid {field} in {request}")
                if request["response_bytes"] != request["expected_bytes"]:
                    raise ValueError(f"{path}: invalid byte count in {request}")
                counts["verified_requests"] += 1
    if actual != expected:
        raise ValueError(f"{path}: missing {expected - actual}, unexpected {actual - expected}")
    return dict(counts=counts, errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    supported = [ep.name for ep in ENDPOINTS if ep.name not in {"qcs-static", "nginx-fpm"}]
    parser.add_argument("--sustained-endpoints", nargs="+", choices=supported, default=supported)
    args = parser.parse_args()
    endpoints = [endpoint for endpoint in ENDPOINTS if endpoint.name == "qcs"]
    results = {
        phase: validate(args.results / phase, phase, endpoints, 3)
        for phase in ("loopback", "network")
    }
    results["bulk_loss"] = check_requests(
        args.results / "bulk-loss" / "trials.jsonl", "1024k.bin", 25, (0, .1, 1, 3)
    )
    results["gallery"] = check_requests(args.results / "gallery" / "trials.jsonl", "page", 0, (0,))
    sustained = load(args.results / "sustained" / "trials.jsonl")
    expected = Counter(
        (endpoint, trial) for endpoint in args.sustained_endpoints for trial in range(1, 4)
    )
    if Counter((row["endpoint"], row["trial"]) for row in sustained) != expected:
        raise ValueError("Incomplete sustained trial coverage")
    sustained_counts = {}
    for row in sustained:
        calls = len(row["call_us"])
        if len(row["ttfb_us"]) != calls or len(row["response_us"]) != calls:
            raise ValueError(f"Inconsistent sustained samples for {row['endpoint']} trial {row['trial']}")
        totals = sustained_counts.setdefault(row["endpoint"], Counter())
        totals.update(verified_requests=calls, request_errors=len(row["error_details"]), trial_rows=1)
    results["sustained"] = sustained_counts
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
