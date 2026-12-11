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


def check_requests(path, expected_rows):
    rows = load(path)
    if len(rows) != expected_rows:
        raise ValueError(f"{path}: expected {expected_rows} trial rows, found {len(rows)}")
    counts = Counter(trial_rows=len(rows))
    errors = Counter()
    for row in rows:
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
    return dict(counts=counts, errors=errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    endpoints = [endpoint for endpoint in ENDPOINTS if endpoint.name == "qcs"]
    results = {
        phase: validate(args.results / phase, phase, endpoints, 3)
        for phase in ("loopback", "network")
    }
    results["bulk_loss"] = check_requests(args.results / "bulk-loss" / "trials.jsonl", 12)
    results["gallery"] = check_requests(args.results / "gallery" / "trials.jsonl", 3)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
