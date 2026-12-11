# SPDX-License-Identifier: CPAL-1.0
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median


def load(path):
    with path.open() as file:
        return [json.loads(line) for line in file]


def latency(samples):
    if not samples:
        return None
    return 1000 * median(samples)


def source(path):
    variants = defaultdict(list)
    for row in load(path):
        variants[row["path"]].append(row)
    for resource, rows in variants.items():
        verified = [r for row in rows for r in row["responses"] if r["verified"]]
        yield dict(label=rows[0]["label"], path=resource,
                   verified=len(verified), attempts=sum(len(row["responses"]) for row in rows),
                   response_p50_ms=latency([r["response_s"] for r in verified]),
                   call_p50_ms=latency([r["elapsed_s"] for r in verified]),
                   goodput_mib_s=median(sum(r["response_bytes"] for r in row["responses"] if r["verified"])
                                        / row["window_s"] / 2**20 for row in rows),
                   median_cpu_pct=median(row["cpu_percent_one_core"] for row in rows),
                   max_rss_mib=max(row["rss_peak"] for row in rows) / 2**20)


def native(path):
    cohorts = defaultdict(list)
    for row in load(path):
        if not row["warmup"]:
            cohorts[(row["rtt_ms"], row["configured_loss_percent"], row["rate_mbit"], row["case"])].append(row)
    for (rtt, loss, rate, case), rows in sorted(cohorts.items()):
        ok = [r for r in rows if "error" not in r]
        yield dict(case=case, rtt_ms=rtt, loss_percent=loss, rate_mbit=rate, trials=len(rows),
                   errors=len(rows) - len(ok), elapsed_p50_s=median(r["elapsed_seconds"] for r in ok) if ok else None,
                   session_payload_mib_s=median(r["logical_bytes"] / (2**20 * r["elapsed_seconds"])
                                                for r in ok) if ok else None,
                   retransmissions=sum(r["client_stats"]["retransmissions"] + r["server_stats"]["retransmissions"]
                                       for r in ok))


def launcher(path):
    cohorts = defaultdict(list)
    for row in load(path):
        if "label" in row and not row["warmup"]:
            cohorts[row["label"]].append(row)
    return {name: dict(median_ms=latency([r["wall_s"] for r in rows if r["verified"]]),
                       trials=len(rows), verified=sum(r["verified"] for r in rows))
            for name, rows in sorted(cohorts.items())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    result = {}
    for name in ("native-loopback", "native-8mib", "native-impairment", "source-baseline", "timer-only",
                 "receipt-only", "feedback-only", "receive-only", "combined-source", "launcher"):
        path = args.directory / f"{name}.jsonl"
        if not path.is_file() or not path.stat().st_size:
            continue
        if name.startswith("native"):
            result[name] = list(native(path))
        elif name == "launcher":
            result[name] = launcher(path)
        else:
            result[name] = list(source(path))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
