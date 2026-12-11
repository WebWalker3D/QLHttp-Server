# SPDX-License-Identifier: CPAL-1.0
"""Fixed-duration one-at-a-time requests with association turnover."""
import argparse
import gzip
import io
import json
import os
from pathlib import Path
import random
import sys
import tempfile
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from deploy import Deployment
from metrics import Sample
from run import ENDPOINTS, client_for, metadata, perform


def micros(seconds):
    return round(seconds * 1e6) if seconds is not None else None


def trial(dep, endpoint, pids, seconds):
    client = client_for(endpoint, dep, 12)
    cases = dep.cases["data.json"]
    result = dict(endpoint=endpoint.name, time_unit="microseconds", runtime_target_s=seconds,
                  ttfb_us=[], response_us=[], call_us=[], error_details=[], new_connections=0,
                  planned_rollovers=0, expected_sha256=cases[0][1])
    try:
        result["warmups"] = [perform(client, cases, None, False)[0] for _ in range(3)]
        attempts = 3
        with Sample(pids) as tracker:
            stop = perf_counter() + seconds
            while perf_counter() < stop:
                if endpoint.scheme == "ql" and attempts >= 90:
                    client.close()
                    attempts = 0
                    result["planned_rollovers"] += 1
                response = perform(client, cases, None, False)[0]
                result["new_connections"] += response["connections"]
                attempts += 1
                if response["error"]:
                    result["error_details"].append(response)
                    if endpoint.scheme == "ql":
                        client.close()
                        attempts = 0
                    continue
                result["ttfb_us"].append(micros(response["ttfb_s"]))
                result["response_us"].append(micros(response["response_s"]))
                result["call_us"].append(micros(response["elapsed_s"]))
        result.update(tracker.result)
        return result
    finally:
        client.close()


def main():
    supported = [ep for ep in ENDPOINTS if ep.name not in {"qcs-static", "nginx-fpm"}]
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--endpoints", nargs="+", choices=[ep.name for ep in supported])
    args = parser.parse_args()
    if args.seconds <= 0 or args.trials < 1:
        parser.error("requires a positive duration and trial count")
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke through benchmark/ns-run.sh")
    out = args.out.resolve()
    out.mkdir(parents=True)
    bundle = args.bundle.resolve()
    (out / "metadata.json").write_text(json.dumps(metadata(bundle), indent=2) + "\n")
    endpoints = [ep for ep in supported if not args.endpoints or ep.name in args.endpoints]
    rng = random.Random(46321)
    with tempfile.TemporaryDirectory(prefix="qcs-sustained-") as tmp:
        dep = Deployment(Path(tmp), bundle, out)
        dep.prepare()
        commands = dep.commands()
        try:
            pids = {name: dep.launch(name, *commands[name]) for name in
                    dict.fromkeys(name for ep in endpoints for name in ep.processes)}
            with (out / "trials.jsonl.gz").open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as zipped:
                with io.TextIOWrapper(zipped, encoding="utf-8", write_through=True) as output:
                    for repeat in range(1, args.trials + 1):
                        rng.shuffle(endpoints)
                        for ep in endpoints:
                            print(f"SUSTAINED {repeat} {ep.name}", flush=True)
                            row = trial(dep, ep, [pids[name] for name in ep.processes], args.seconds)
                            output.write(json.dumps(dict(row, trial=repeat), separators=(",", ":")) + "\n")
                            output.flush()
        finally:
            dep.stop()


if __name__ == "__main__":
    main()
