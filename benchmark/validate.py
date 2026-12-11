# SPDX-License-Identifier: CPAL-1.0
"""Check trial coverage, status/length/hash accounting and supported protocol versions."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from run import ENDPOINTS, jobs, scenarios
from summarize import load


def key(endpoint, work, fresh, trial, net):
    return endpoint, work, fresh, trial, net["rtt_ms"], net["loss_percent"], net["rate_mbit"], net["outage"]


def validate(path, phase, endpoints, trials):
    from dataclasses import asdict

    observed = load(path / "trials.jsonl")
    expected = Counter(key(ep.name, work, fresh, trial, asdict(net))
                       for net in scenarios(phase) for ep, work, fresh in jobs(net, endpoints)
                       for trial in range(1, trials + 1))
    actual = Counter()
    counts = Counter()
    errors = Counter()
    for row in observed:
        ep = row["endpoint"]
        actual[key(ep, row["workload"], row["mode"] == "fresh", row["trial"], row["network"])] += 1
        counts["trial_rows"] += 1
        if row.get("setup_error"):
            counts["setup_failures"] += 1
            errors[row["setup_error"]] += 1
        for probe in row.get("recovery_probes", []):
            for response in probe["responses"]:
                counts["recovery_probes"] += 1
                if response["error"]:
                    counts["recovery_probe_errors"] += 1
                else:
                    assert response["sha256"] == response["expected_sha256"], response
                    counts["verified_recovery_probes"] += 1
        if "prime" in row:
            counts["failed_priming_attempts"] += not row["prime"]["verified"]
        for operation in row["operations"]:
            for req in operation["requests"]:
                counts["measured_requests"] += 1
                if req["error"]:
                    counts["request_errors"] += 1
                    errors[req["error"]] += 1
                    continue
                counts["verified_requests"] += 1
                for column in ("status", "sha256"):
                    assert req[column] == req["expected_" + column], req
                assert req["response_bytes"] == req["expected_bytes"], req
                if req["status"] == 206:
                    assert req["content_range"] == "bytes 1024-2047/1048576", req
                if ep.startswith("qcs"):
                    assert "http_version" not in req, req
                else:
                    assert req["http_version"] == (30 if ep == "nginx-h3" else 2), req
                if row["mode"] == "fresh":
                    assert req["connections"] == 1, req
                elif req["connections"]:
                    counts["successful_requests_with_new_connection_in_reuse_cohort"] += 1
    missing = expected - actual
    unexpected = actual - expected
    if missing or unexpected:
        raise ValueError(f"Incomplete matrix, missing={list(missing.elements())}, unexpected={list(unexpected.elements())}")
    return dict(counts=counts, errors=errors)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    results = {}
    for phase in ("loopback", "network"):
        selected = [ep for ep in ENDPOINTS if phase == "loopback" or ep.name not in {"qcs-static", "nginx-fpm"}]
        results[phase] = validate(args.results / phase, phase, selected, args.trials)
    gallery = args.results / "gallery" / "trials.jsonl"
    if gallery.exists() or Path(str(gallery) + ".gz").exists():
        rows = load(gallery)
        assert len(rows) == len(ENDPOINTS) * args.trials
        results["gallery"] = dict(
            trial_rows=len(rows), setup_failures=sum(bool(r.get("setup_error")) for r in rows),
            verified_requests=sum(not request["error"] for r in rows for op in r["operations"] for request in op["requests"]),
            request_errors=sum(bool(request["error"]) for r in rows for op in r["operations"] for request in op["requests"]))
    sustained = args.results / "sustained" / "trials.jsonl.gz"
    if sustained.exists():
        rows = load(sustained.with_suffix(""))
        assert len(rows) == (len(ENDPOINTS) - 2) * args.trials
        for r in rows:
            assert len(r["ttfb_us"]) == len(r["response_us"]) == len(r["call_us"])
        results["sustained"] = dict(trial_rows=len(rows),
                                    verified_requests=sum(len(r["response_us"]) for r in rows),
                                    request_errors=sum(len(r["error_details"]) for r in rows))
    bulk = args.results / "bulk-loss" / "trials.jsonl"
    if bulk.exists() or Path(str(bulk) + ".gz").exists():
        rows = load(bulk)
        assert len(rows) == (len(ENDPOINTS) - 2) * 4 * args.trials
        results["bulk_loss"] = dict(
            trial_rows=len(rows), setup_failures=sum(bool(r.get("setup_error")) for r in rows),
            verified_requests=sum(not req["error"] for r in rows for op in r["operations"] for req in op["requests"]),
            request_errors=sum(bool(req["error"]) for r in rows for op in r["operations"] for req in op["requests"]))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
