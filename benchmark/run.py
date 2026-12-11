# SPDX-License-Identifier: CPAL-1.0
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from time import perf_counter, sleep

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from clients import Curl, Quantum
from deploy import BASE_PORT, Deployment, run
from metrics import Sample, proc_tree
from gallery import gallery

STATIC = {"index.html", "data.json", "1k.bin", "64k.bin", "256k.bin", "1024k.bin", "4096k.bin",
          "8192k.bin", "page", "conditional", "range"}
PHP = {"php", "form", "multipart"}


@dataclass(frozen=True)
class Endpoint:
    name: str
    scheme: str
    offset: int
    processes: tuple
    workloads: frozenset


ENDPOINTS = [
    Endpoint("qcs", "ql", 0, ("qcs",), STATIC | PHP | {"node"}),
    Endpoint("qcs-static", "ql", 6, ("qcs-static",), STATIC),
    Endpoint("nginx-http", "http", 1, ("nginx",), STATIC),
    Endpoint("nginx-https", "https", 2, ("nginx",), STATIC),
    Endpoint("nginx-h3", "h3", 2, ("nginx",), STATIC),
    Endpoint("nginx-fpm", "http", 3, ("nginx", "fpm"), STATIC | PHP),
    Endpoint("apache", "http", 4, ("apache",), STATIC),
    Endpoint("node-http", "http", 5, ("node",), STATIC | PHP | {"node", "node-fresh"}),
]


@dataclass(frozen=True)
class Network:
    rtt_ms: int = 0
    loss_percent: float = 0
    rate_mbit: int = 0
    outage: bool = False

    def apply(self, seed):
        if not os.environ.get("QCS_BENCH_NETNS") == os.readlink("/proc/self/ns/net"):
            raise RuntimeError("Traffic control requires benchmark/ns-run.sh")
        if not (self.rtt_ms or self.loss_percent or self.rate_mbit):
            run("sudo", "-n", "tc", "qdisc", "replace", "dev", "lo", "root", "pfifo", "limit", "10000")
            return
        command = ["sudo", "-n", "tc", "qdisc", "replace", "dev", "lo", "root",
                   "netem", "limit", "10000", "delay", f"{self.rtt_ms / 2}ms",
                   "loss", "random", f"{self.loss_percent}%", "seed", str(seed)]
        if self.rate_mbit:
            command += ["rate", f"{self.rate_mbit}mbit"]
        run(*command)


def observed(*args):
    try:
        return run(*args)
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        return {"error": str(exc), "output": getattr(exc, "output", None)}


def metadata(bundle):
    versions = {
        "kernel": ["uname", "-srvm"], "cpu": ["lscpu"], "distro": ["cat", "/etc/os-release"],
        "ram": ["free", "-b"], "curl": ["curl", "-V"], "nginx": ["nginx", "-V"],
        "apache": ["httpd", "-V"], "fpm": ["php-fpm", "-v"], "node_system": ["node", "--version"],
        "openssl": ["openssl", "version", "-a"], "tc": ["tc", "-V"],
        "loopback_link": ["ip", "-details", "link", "show", "lo"], "loopback_offloads": ["ethtool", "-k", "lo"], "python": [sys.executable, "-VV"],
        "pip": [sys.executable, "-m", "pip", "freeze"], "git": ["git", "rev-parse", "HEAD"],
        "enabled_fpm_modules": ["php-fpm", "-m"],
        "qcs_sha256": ["sha256sum", str(bundle / "lib/qcs/qcs-core"), str(bundle / "manifest.json"), str(bundle / "runtimes/node/bin/node.real"), str(bundle / "runtimes/php/bin/php-cgi.real")],
        "qcs": [str(bundle / "bin/qcs"), "--version"],
        "qcs_selftest": [str(bundle / "bin/qcs"), "self-test"],
        "qcs_verify_bundle": [str(bundle / "bin/qcs"), "verify-bundle"],
        "bundle_disk_allocated": ["du", "-sB1", "--exclude=.git", str(bundle)],
        "bundle_disk_apparent": ["du", "-sb", "--exclude=.git", str(bundle)],
        "bundle_versions": ["tail", "-14", str(bundle / "manifest.json")],
        "packages": ["rpm", "-q", "--qf", "%{NAME} %{VERSION}-%{RELEASE} %{SIZE}\n",
                     "nginx", "nginx-core", "nginx-filesystem", "httpd", "httpd-core", "httpd-filesystem",
                     "php-fpm", "php-common", "php-opcache", "nodejs", "nodejs-libs", "libcurl"],
    }
    return {key: observed(*args) for key, args in versions.items()} | {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "argv": sys.argv, "namespace": os.readlink("/proc/self/ns/net"),
        "affinity": sorted(os.sched_getaffinity(0)), "load": os.getloadavg(),
    }


def client_for(endpoint, deploy, timeout):
    if endpoint.scheme == "ql":
        config = deploy.qcs_dir / "client.toml"
        if endpoint.offset:
            alternate = deploy.qcs_dir / "static-client.toml"
            alternate.write_text(config.read_text().replace(f"port = {BASE_PORT}", f"port = {BASE_PORT + 6}"))
            config = alternate
        return Quantum(config, timeout)
    return Curl(deploy.library, endpoint.scheme, BASE_PORT + endpoint.offset, deploy.ca, timeout)


def perform(client, cases, etag, fresh):
    responses = []
    for path, expected, size, status, header, payload in cases:
        if header and "{etag}" in header:
            header = header.format(etag=etag)
        fields, result = client.request(path, header, payload, fresh)
        result.update(path=path, expected_status=status, expected_sha256=expected,
                      expected_bytes=size, request_bytes=len(payload or b""), content_range=fields.get("content-range"))
        if not result["error"] and (result["status"], result["sha256"], result["response_bytes"]) != (status, expected, size):
            result["error"] = "status or body hash/length mismatch"
        if status == 206 and result["content_range"] != "bytes 1024-2047/1048576":
            result["error"] = result["error"] or "unexpected Content-Range"
        responses.append(result)
        if result["error"]:
            break
    return responses


def count_for(workload, fresh, network, smoke):
    if smoke:
        return 1
    if network != Network():
        return 3 if not fresh else 2
    if fresh:
        return 20
    return {
        "8192k.bin": 5, "4096k.bin": 8, "1024k.bin": 15, "256k.bin": 25,
        "64k.bin": 50, "multipart": 30, "page": 10,
        "php": 50, "form": 50, "node": 50, "node-fresh": 50, "sustained": 90,
    }.get(workload, 90)


def benchmark_trial(endpoint, deployment, pids, workload, fresh, setup, trial, args):
    index = "data.json" if workload in {"sustained", "recovery"} else workload
    cases = deployment.cases[index if index != "node-fresh" else "node"]
    if index == "node-fresh":
        cases = [(path.replace("/api?", "/api-fresh?"), *rest) for path, *rest in cases]
    timeout = args.timeout if setup == Network() or setup.rate_mbit or workload == "1024k.bin" else args.network_timeout
    client = client_for(endpoint, deployment, timeout)
    row = dict(endpoint=endpoint.name, workload=workload, mode="fresh" if fresh else "reused",
               trial=trial, network=asdict(setup), warmups=[], operations=[], recovery_probes=[])
    outage_thread = None
    try:
        fields, prime = client.request("/data.json", None, None, fresh)
        expected = deployment.cases["data.json"][0]
        prime["verified"] = (prime["sha256"] == expected[1] and prime["status"] == expected[3] and not prime["error"])
        if not prime["verified"] and not prime["error"]:
            prime["error"] = "priming response did not verify"
        row["prime"] = prime
        etag = fields.get("etag")
        if workload == "conditional" and not etag:
            row["setup_error"] = "conditional workload could not obtain ETag"
        elif not prime["verified"] and not fresh:
            row["setup_error"] = "established connection could not be primed"
        if row.get("setup_error"):
            return row
        if workload == "recovery":
            onset = perf_counter()
            Network(setup.rtt_ms, 100).apply(args.seed + trial)
            row["outage_active_s"] = perf_counter() - onset

            def restore():
                sleep(.25)
                try:
                    setup.apply(args.seed + trial)
                    row["link_restored_s"] = perf_counter() - onset
                except subprocess.CalledProcessError as exc:
                    row["restore_error"] = exc.output

            outage_thread = Thread(target=restore)
            outage_thread.start()
        elif setup == Network():
            for _ in range(1 if args.smoke else 3):
                row["warmups"].append(perform(client, cases, etag, fresh))
                if row["warmups"][-1][-1]["error"] and not fresh:
                    break

        count = count_for(workload, fresh, setup, args.smoke)
        if not fresh and setup == Network():
            # Reserve the priming request and warmup objects inside QCS's
            # default 100-request admission cap for every endpoint.
            warmup_requests = sum(len(warmup) for warmup in row["warmups"])
            count = min(count, (99 - 1 - warmup_requests) // len(cases))
        with Sample(pids) as sample:
            for _ in range(count):
                start = perf_counter()
                responses = perform(client, cases, etag, fresh)
                row["operations"].append(dict(wall_s=perf_counter() - start, requests=responses))
                if workload == "recovery":
                    break
        row.update(sample.result)
        if outage_thread:
            outage_thread.join()
            row["recovery_probes"].append(dict(mode="same_client", responses=perform(client, cases, etag, False)))
            client.close()
            client = client_for(endpoint, deployment, args.network_timeout)
            row["recovery_probes"].append(dict(mode="new_client", responses=perform(client, cases, etag, False)))
        return row
    finally:
        if outage_thread:
            outage_thread.join()
        client.close()


def scenarios(phase):
    if phase == "loopback":
        yield Network()
    else:
        for rtt in (10, 25, 50, 100, 200):
            for loss in (0, .1, 1, 3):
                yield Network(rtt, loss)
        for rate in (10, 50, 100):
            yield Network(25, 0, rate)
        yield Network(50, 0, 0, True)


def jobs(setup, endpoints):
    for ep in endpoints:
        if setup == Network():
            for workload in sorted(ep.workloads | {"sustained"}):
                yield ep, workload, False
            yield ep, "data.json", True
            yield ep, "64k.bin", True
        elif setup.outage:
            yield ep, "recovery", False
        elif setup.rate_mbit:
            yield ep, "1024k.bin", False
        else:
            yield ep, "data.json", False
            yield ep, "data.json", True
            if not setup.loss_percent:
                yield ep, "64k.bin", False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--phase", choices=("loopback", "network"), default="loopback")
    parser.add_argument("--skip-scenarios", type=int, default=0, help="skip completed leading network scenarios")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=46321)
    parser.add_argument("--timeout", type=float, default=12)
    parser.add_argument("--network-timeout", type=float, default=3)
    parser.add_argument("--endpoints", nargs="+", choices=[ep.name for ep in ENDPOINTS])
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--loss-check", action="store_true", help="run larger transfers with independent netem seeds")
    parser.add_argument("--gallery", action="store_true", help="run the larger gallery page as a separate loopback suite")
    args = parser.parse_args()
    if not 0 <= args.skip_scenarios < 24 or (args.skip_scenarios and (args.phase != "network" or args.loss_check)):
        parser.error("--skip-scenarios requires the standard network matrix and a value from 0 to 23")
    if args.loss_check and args.phase != "network":
        parser.error("loss-check requires --phase network")
    if args.gallery and args.phase != "loopback":
        parser.error("gallery is a separate loopback suite")
    if args.trials < 1 or args.timeout <= 0 or args.network_timeout <= 0:
        parser.error("requires positive trial count and deadlines")
    if os.environ.get("QCS_BENCH_NETNS") != os.readlink("/proc/self/ns/net"):
        parser.error("invoke through benchmark/ns-run.sh for uncontaminated interface counts")
    if args.phase == "network":
        run("sudo", "-n", "ip", "link", "set", "dev", "lo", "mtu", "1500")
        run("sudo", "-n", "ethtool", "-K", "lo", "tso", "off", "gso", "off", "gro", "off")
    out = args.out.resolve()
    out.mkdir(parents=True)
    bundle = args.bundle.resolve()
    (out / "metadata.json").write_text(json.dumps(metadata(bundle), indent=2) + "\n")
    with tempfile.TemporaryDirectory(prefix="qcs-bench-") as tmp:
        dep = Deployment(Path(tmp), bundle, out)
        dep.prepare()
        if args.gallery:
            dep.cases["page"] = gallery(dep.site)
        commands = dep.commands()
        names_for_phase = args.endpoints
        if not names_for_phase and args.phase == "network":
            names_for_phase = ["qcs", "nginx-http", "nginx-https", "nginx-h3", "apache", "node-http"]
        selected = [ep for ep in ENDPOINTS if not names_for_phase or ep.name in names_for_phase]
        names = list(dict.fromkeys(name for ep in selected for name in ep.processes))
        failed = {}
        pids = {}
        rng = random.Random(args.seed)
        try:
            startup_rounds = 1 if args.smoke or args.gallery or args.phase == "network" else args.trials + 1
            for repeat in range(startup_rounds):
                for name in names:
                    if name in failed:
                        continue
                    command, probe = commands[name]
                    try:
                        pids[name] = dep.launch(name, command, probe)
                    except RuntimeError as exc:
                        failed[name] = str(exc)
                        print(f"STARTUP FAILURE {name} {exc}", flush=True)
                if repeat + 1 < startup_rounds:
                    dep.stop()
            sleep(.25)
            idle = {name: proc_tree([pid])[1] for name, pid in pids.items() if name not in failed}
            (out / "startup.json").write_text(json.dumps(dict(attempts=dep.startups, failures=failed, idle_rss=idle), indent=2) + "\n")
            with (out / "trials.jsonl").open("w", buffering=1) as output, (out / "netem.jsonl").open("w", buffering=1) as tc_log:
                setups = ([Network(25, loss) for loss in (0, .1, 1, 3)]
                          if args.loss_check else scenarios(args.phase))
                for scenario_index, setup in enumerate(setups):
                    if scenario_index >= args.skip_scenarios:
                        print(f"START {setup}", flush=True)
                    for trial in range(1, args.trials + 1):
                        if args.gallery:
                            tasks = [(ep, "page", False) for ep in selected]
                        elif args.loss_check:
                            tasks = [(ep, "1024k.bin", False) for ep in selected]
                        else:
                            tasks = list(jobs(setup, selected))
                        rng.shuffle(tasks)
                        if scenario_index < args.skip_scenarios:
                            continue
                        seed = args.seed + trial
                        for index, (ep, workload, fresh) in enumerate(tasks):
                            if args.loss_check:
                                seed = args.seed + scenario_index * 1000 + trial * len(tasks) + index
                            if any(name in failed for name in ep.processes):
                                row = dict(endpoint=ep.name, workload=workload, trial=trial,
                                           mode="fresh" if fresh else "reused", network=asdict(setup),
                                           setup_error="dependency startup failed", operations=[])
                            else:
                                if args.phase == "network":
                                    setup.apply(seed)
                                row = benchmark_trial(ep, dep, [pids[name] for name in ep.processes],
                                                      workload, fresh, setup, trial, args)
                                if args.phase == "network":
                                    tc_log.write(json.dumps(dict(endpoint=ep.name, workload=workload, trial=trial,
                                                                seed=seed, qdisc=run("tc", "-s", "-j", "qdisc", "show", "dev", "lo"))) + "\n")
                            output.write(json.dumps(row, separators=(",", ":")) + "\n")
        finally:
            dep.stop()
            for path in dep.root.glob("*-error.log"):
                shutil.copyfile(path, out / path.name)
    print(f"FINISHED {out}", flush=True)


if __name__ == "__main__":
    main()
