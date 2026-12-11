# SPDX-License-Identifier: CPAL-1.0
"""Summarize independent QLS6 follow-up trials."""
from collections import defaultdict
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "campaign"))
from summarize_probes import source

ROOT = Path(__file__).resolve().parent


def rows(name):
    with (ROOT / f"{name}.jsonl").open() as handle:
        return [json.loads(line) for line in handle]


def summarize_network(name):
    cohorts = defaultdict(list)
    for row in rows(name):
        cohorts[row["variant"]].append(row)
    result = {}
    for variant, trials in cohorts.items():
        requests = [request for row in trials for op in row["operations"] for request in op["requests"]]
        valid = [request["response_s"] for request in requests if not request["error"]]
        result[variant] = dict(trials=len(trials), measured=len(requests), verified=len(valid),
                               errors=[r["error"] for r in requests if r["error"]],
                               median_response_s=median(valid) if valid else None,
                               max_response_s=max(valid, default=None))
    return result


def summarize_native():
    cohorts = defaultdict(list)
    for row in rows("native-timed"):
        if not row["warmup"]:
            cohorts[row["case"]].append(row)
    result = {}
    for case, trials in cohorts.items():
        successful = [row for row in trials if row.get("verified_ns")]
        result[case] = dict(trials=len(trials), verified_trials=len(successful),
                            verified_p50_s=median(row["verified_ns"] / 1e9 for row in successful),
                            verified_mib_s=median((row["logical_bytes"] / 2**20) / (row["verified_ns"] / 1e9)
                                                  for row in successful))
    return result


def summarize_pressure(name):
    cohorts = defaultdict(list)
    for record in rows(name):
        if record["traced"]:
            continue
        row = record["trial_result"]
        verified_bytes = sum(r["response_bytes"] for operation in row["operations"]
                             for r in operation["requests"] if not r["error"])
        cohorts[f'{row["network"]["rtt_ms"]}/{record["mode"]}'].append(verified_bytes / row["window_s"] / 2**20)
    return {key: dict(trials=len(values), p50_mib_s=median(values)) for key, values in sorted(cohorts.items())}


if __name__ == "__main__":
    summary = {}
    for name in ("receipt-trials", "source-receipt-trials", "rto-trials", "rto-untraced",
                 "tick-trials", "qualification", "send-tick-trials"):
        if (ROOT / f"{name}.jsonl").exists():
            summary[name] = summarize_network(name)
    for name in ("control", "cache", "frames", "burst", "ack-prefix", "ack-prefix-repeat", "combined"):
        path = ROOT / f"{name}.jsonl"
        if path.exists():
            summary[name] = list(source(path))
    if (ROOT / "native-timed.jsonl").is_file():
        summary["native-timed"] = summarize_native()
    for name in ("pressure-trials", "pressure-repeat"):
        if (ROOT / f"{name}.jsonl").is_file():
            summary[name] = summarize_pressure(name)
    print(json.dumps(summary, indent=2))
