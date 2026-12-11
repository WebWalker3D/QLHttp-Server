# SPDX-License-Identifier: CPAL-1.0
"""Focused campaign probes using the immutable benchmark's clients and fixtures."""
import argparse
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from time import perf_counter

sys.path.append(str(Path(__file__).resolve().parents[1]))
from deploy import Deployment, log_ready


def source_probe(args, dep):
    from clients import Quantum
    from metrics import Sample
    from workloads import digest

    command = [sys.executable, "-m", "qcs", "serve", "--config", dep.qcs_dir / "server.toml"]
    pid = dep.launch("source-qcs", command, log_ready('"listening"'))
    for repeat in range(3):
        for path, count in [("/data.json", 60), ("/8192k.bin", 3)]:
            client = Quantum(dep.qcs_dir / "client.toml", timeout=25)
            target = digest(dep.files[path])
            try:
                warmup = client.request(path, None, None, False)[1]
                responses = []
                with Sample([pid]) as resources:
                    for _ in range(count):
                        _, response = client.request(path, None, None, False)
                        response["verified"] = (response["status"] == 200 and response["sha256"] == target
                                                and response["error"] is None)
                        responses.append(response)
                print(json.dumps(dict(label=args.label, trial=repeat + 1, path=path, warmup=warmup,
                                      responses=responses, **resources.result)), flush=True)
            finally:
                client.close()


def launcher_probe(args, dep):
    target = str(dep.site / "app.php")
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LD_LIBRARY_PATH": "",
           "_PYI_BENCH_PROBE": "must be scrubbed", "QCS_BUNDLE_ROOT": "/untrusted"}
    php_env = env | {"REDIRECT_STATUS": "200", "SCRIPT_FILENAME": target, "REQUEST_METHOD": "GET",
                     "QUERY_STRING": "n=1000", "CONTENT_LENGTH": "0"}
    worker = str(args.worker.resolve())
    old = [dep.qcs, "__worker__"]
    new = [worker]
    baseline = ["/usr/bin/true"]
    variants = {
        "exec-true": (baseline, env),
        "frozen-true": (old + ["5", "0", *baseline], env),
        "native-true": (new + ["5", "0", *baseline], env),
        "frozen-php": (old + ["5", str(512 * 1024 * 1024), dep.php, "-c", dep.ini], php_env),
        "native-php": (new + ["5", str(512 * 1024 * 1024), dep.php, "-c", dep.ini], php_env),
    }
    # Test the effective child policy independently of timing.
    inspect = ("import json,os,resource; print(json.dumps({'limits':"
               "[resource.getrlimit(x) for x in (resource.RLIMIT_CPU,resource.RLIMIT_AS,"
               "resource.RLIMIT_CORE,resource.RLIMIT_NOFILE)],"
               "'env':sorted(k for k in os.environ if k in "
               "('LD_LIBRARY_PATH','LD_LIBRARY_PATH_ORIG','QCS_BUNDLE_ROOT') or k.startswith('_PYI_'))}))")
    for prefix in (old, new):
        inspected = subprocess.run([*prefix, "5", "536870912", "/usr/bin/python3", "-c", inspect],
                                   env=env, check=True, capture_output=True, text=True)
        policy = json.loads(inspected.stdout)
        assert policy == {"limits": [[5, 5], [536870912, 536870912], [0, 0], [64, 64]], "env": []}, policy
        print(json.dumps(dict(policy=policy, command=list(map(str, prefix)))), flush=True)
    rng = random.Random(1924)
    for trial in range(33):
        order = list(variants)
        rng.shuffle(order)
        for label in order:
            command, environ = variants[label]
            start = perf_counter()
            proc = subprocess.run(command, env=environ, capture_output=True, timeout=10)
            elapsed = perf_counter() - start
            body = proc.stdout.replace(b"\r\n", b"\n").partition(b"\n\n")[2]
            verified = proc.returncode == 0 and ("php" not in label or body == b'{"total":500500}')
            print(json.dumps(dict(label=label, trial=trial, warmup=trial < 3, wall_s=elapsed,
                                  returncode=proc.returncode, verified=verified,
                                  stderr=proc.stderr.decode(errors="replace"))), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--label", default="source")
    parser.add_argument("--worker", type=Path)
    args = parser.parse_args()
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke using benchmark/ns-run.sh")
    with tempfile.TemporaryDirectory(prefix="qcs-perf-probe-") as work:
        directory = Path(work)
        dep = Deployment(directory, args.bundle.resolve(), directory)
        dep.prepare()
        try:
            if args.worker:
                launcher_probe(args, dep)
            else:
                source_probe(args, dep)
        finally:
            dep.stop()


if __name__ == "__main__":
    main()
