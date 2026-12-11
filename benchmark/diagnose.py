# SPDX-License-Identifier: CPAL-1.0
"""Separate stack sampling and subprocess startup from the baseline runs."""

import argparse
import cProfile
import json
import os
from pathlib import Path
import pstats
import random
import subprocess
import sys
import tempfile
from time import perf_counter, process_time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clients import Curl, Quantum
from deploy import BASE_PORT, Deployment, log_ready
from workloads import digest


def startup(dep, result):
    php_env = {
        "REDIRECT_STATUS": "200", "SCRIPT_FILENAME": str(dep.site / "app.php"),
        "REQUEST_METHOD": "GET", "QUERY_STRING": "n=1000",
        "GATEWAY_INTERFACE": "CGI/1.1", "CONTENT_LENGTH": "0", "LANG": "C.UTF-8", "PATH": "/usr/bin:/bin",
    }
    meta = b'{"method":"GET","url":"/api?n=1000","path":"/api","query":"n=1000","headers":{},"bodyBytes":0,"maxBodyBytes":8388608}\n'
    env = {"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"}
    node = [dep.node, "--max-old-space-size=128", dep.worker, dep.root / "app.mjs"]
    php = [dep.php, "-c", dep.ini]
    wrap = [dep.qcs, "__worker__", "5"]
    probes = {
        "qcs-version": ([dep.qcs, "--version"], b"", env, False),
        "qcs-worker-true": (wrap + ["0", "/usr/bin/true"], b"", env, False),
        "exec-true": (["/usr/bin/true"], b"", env, False),
        "node-empty": ([dep.node, "-e", ""], b"", env, False),
        "php-cgi-app": (php, b"", php_env, True),
        "qcs-wrapped-php-cgi-app": (wrap + [str(512 * 1024 * 1024)] + php, b"", php_env, True),
        "node-worker-app": (node, meta, env, True),
        "qcs-wrapped-node-worker-app": (wrap + ["0"] + node, meta, env, True),
    }
    rng = random.Random(8342)
    with result.open("w", buffering=1) as out:
        for repeat in range(23):
            order = list(probes)
            rng.shuffle(order)
            for name in order:
                cmd, data, environ, cgi = probes[name]
                start = perf_counter()
                proc = subprocess.run(cmd, input=data, capture_output=True, env=environ, cwd=dep.site, timeout=10)
                wall = perf_counter() - start
                raw = proc.stdout.replace(b"\r\n", b"\n")
                body = raw.partition(b"\n\n")[2] if cgi else raw
                verified = (not proc.returncode and (not cgi or body == b'{"total":500500}'))
                out.write(json.dumps(dict(name=name, warmup=repeat < 3, repeat=repeat, wall_s=wall, verified=verified,
                                          status=proc.returncode, sha256=digest(body),
                                          command=list(map(str, cmd)), stderr=proc.stderr.decode(errors="replace"))) + "\n")


def sample(dep, out, name, target, fresh, duration, warm_count, profile_client=True):
    label = f"qcs-{name}"
    command, probe = dep.commands()["qcs"]
    pid = dep.launch(label, command, probe)
    path = out / f"{label}-server.stacks"
    # The bundled server is unmodified. py-spy samples its Python and native stacks.
    spy_command = [str(Path(sys.executable).with_name("py-spy")), "record", "--pid", str(pid), "--native", "--subprocesses", "--format",
                   "raw", "--rate", "101", "--duration", str(duration), "--output", str(path)]
    profiler = cProfile.Profile(timer=process_time) if profile_client else None
    client = Quantum(dep.qcs_dir / "client.toml", timeout=12)
    requests = []
    spy = None
    try:
        for _ in range(warm_count):
            client.request(target, None, None, fresh)
        with (out / f"{label}-py-spy.log").open("w") as log:
            spy = subprocess.Popen(spy_command, stdout=log, stderr=log)
            start = perf_counter()
            if profiler:
                profiler.enable()
            while spy.poll() is None:
                if len(requests) and not fresh and (len(requests) + warm_count) % 90 == 0:
                    client.close()
                _, response = client.request(target, None, None, fresh)
                requests.append(response)
            if profiler:
                profiler.disable()
        elapsed = perf_counter() - start
        if profiler:
            pstats.Stats(profiler).dump_stats(str(out / f"{label}-client.prof"))
            with (out / f"{label}-client.txt").open("w") as handle:
                pstats.Stats(profiler, stream=handle).strip_dirs().sort_stats("time").print_stats(60)
        (out / f"{label}.json").write_text(json.dumps(dict(
            command=spy_command, exit=spy.returncode, wall_s=elapsed, requests=requests), indent=2) + "\n")
    finally:
        if spy and spy.poll() is None:
            spy.terminate()
            spy.wait()
        client.close()
        dep.stop()


def negotiated_tls(dep, out):
    config = dep.root / "nginx.conf"
    original = config.read_text()
    raw = out / "nginx-tls-negotiation.log"
    config.write_text(original.replace(
        "access_log off;",
        f"log_format negotiated '$server_protocol $ssl_protocol $ssl_cipher $ssl_curve';\n"
        f"  access_log {raw} negotiated;"))
    try:
        dep.launch("nginx-negotiation", *dep.commands()["nginx"])
        records = []
        for scheme in ("https", "h3"):
            client = Curl(dep.library, scheme, BASE_PORT + 2, dep.ca, timeout=12)
            try:
                _, response = client.request("/data.json", None, None, True)
                records.append(dict(scheme=scheme, **response))
            finally:
                client.close()
        (out / "nginx-tls-negotiation.json").write_text(json.dumps(records, indent=2) + "\n")
    finally:
        dep.stop()
        config.write_text(original)


def cpu_source(dep, out, label, target, count, fresh):
    name = f"source-{label}"
    server_command = [sys.executable, str(Path(__file__).with_name("profile_server.py")),
                      dep.qcs_dir / "server.toml", out / name]
    dep.launch(name, server_command, log_ready('"listening"'))
    client = Quantum(dep.qcs_dir / "client.toml", timeout=12)
    requests = []
    try:
        for _ in range(count):
            _, response = client.request(target, None, None, fresh)
            requests.append(response)
        (out / (name + ".json")).write_text(json.dumps(requests, indent=2) + "\n")
    finally:
        client.close()
        dep.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--duration", type=int, default=8)
    parser.add_argument("--bulk-rerun", action="store_true", help="sample the frozen server with an unprofiled client")
    args = parser.parse_args()
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke through benchmark/ns-run.sh")
    out = args.out.resolve()
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="qcs-profile-") as tmp:
        dep = Deployment(Path(tmp), args.bundle.resolve(), out)
        dep.prepare()
        if args.bulk_rerun:
            sample(dep, out, "8mib", "/8192k.bin", False, args.duration, warm_count=2, profile_client=False)
            cpu_source(dep, out, "1mib", "/1024k.bin", 12, False)
            return
        startup(dep, out / "runtime-startup.jsonl")
        negotiated_tls(dep, out)
        for name, target, fresh in [
            ("json", "/data.json", False), ("handshake", "/data.json", True),
            ("8mib", "/8192k.bin", False), ("php", "/app.php?n=1000", False),
            ("node", "/api?n=1000", False),
        ]:
            sample(dep, out, name, target, fresh, args.duration, warm_count=2)
        cpu_source(dep, out, "json", "/data.json", 60, False)
        cpu_source(dep, out, "handshake", "/data.json", 30, True)
        cpu_source(dep, out, "8mib", "/8192k.bin", 5, False)


if __name__ == "__main__":
    main()
