# SPDX-License-Identifier: CPAL-1.0
import argparse
import csv
import gzip
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median

EPS = ["qcs", "qcs-static", "nginx-http", "nginx-https", "nginx-h3", "nginx-fpm", "apache", "node-http"]
COLORS = ["#9d204b", "#e77f9f", "#158059", "#315bb3", "#6b3f9e", "#6d7d24", "#a85a13", "#455766"]


def load(path):
    if path.exists():
        handle = path.open()
    else:
        handle = gzip.open(str(path) + ".gz", "rt")
    with handle:
        return [json.loads(line) for line in handle]


def quantile(samples, p):
    if not samples:
        return None
    values = sorted(samples)
    rank = (len(values) - 1) * p
    low = int(rank)
    high = math.ceil(rank)
    return values[low] + (values[high] - values[low]) * (rank - low)


def scaled(samples, scale=1, p=.5):
    value = quantile([sample for sample in samples if sample is not None], p)
    return value * scale if value is not None else None


def summarize(rows):
    groups = defaultdict(list)
    for x in rows:
        net = x["network"]
        groups[(x["endpoint"], x["workload"], x["mode"], net["rtt_ms"], net["loss_percent"],
                net["rate_mbit"], net["outage"])].append(x)
    for (ep, work, mode, rtt, loss, rate, outage), group in sorted(groups.items()):
        operational = [x for x in group if "window_s" in x]
        requests = [req for x in operational for op in x["operations"] for req in op["requests"]]
        good = [req for req in requests if not req["error"]]
        output = dict(endpoint=ep, workload=work, mode=mode, rtt_ms=rtt, loss_percent=loss,
                      rate_mbit=rate, outage=outage, trials=len(group), measured_trials=len(operational),
                      setup_failures=len(group) - len(operational), attempts=len(requests),
                      verified=len(good), errors=len(requests) - len(good),
                      measurement_error_pct=(100 * (len(requests) - len(good)) / len(requests) if requests else None),
                      priming_errors=sum(not x.get("prime", {}).get("verified", False) for x in group),
                      new_connections=sum(r["connections"] for r in requests),
                      median_ops_count=scaled([sum(all(not req["error"] for req in op["requests"])
                                                   for op in x["operations"]) for x in operational]))
        for field, source in [("ttfb", "ttfb_s"), ("response", "response_s"), ("client_call", "elapsed_s"),
                              ("tcp_connect", "connect_s"), ("crypto_ready", "crypto_ready_s"),
                              ("pretransfer", "pretransfer_s"), ("teardown", "teardown_s")]:
            numbers = [r.get(source) for r in good]
            if field in {"tcp_connect", "crypto_ready", "pretransfer"}:
                numbers = [r.get(source) for r in good if r.get("connections") and r.get(source)]
            for pct in (50, 95, 99):
                output[f"{field}_p{pct}_ms"] = scaled(numbers, 1000, pct / 100)
        for pct in (50, 95, 99):
            wall = [op["wall_s"] for x in operational for op in x["operations"]
                    if all(not r["error"] for r in op["requests"])]
            output[f"operation_p{pct}_ms"] = scaled(wall, 1000, pct / 100)
        rates, goodput, wire, cpu, cpu_pct, rss_avg, rss_max = [], [], [], [], [], [], []
        for x in operational:
            valid = [r for op in x["operations"] for r in op["requests"] if not r["error"]]
            rates.append(len(valid) / x["window_s"])
            goodput.append(sum(r["response_bytes"] for r in valid) / x["window_s"] / 2**20)
            if valid:
                wire.append(x["loopback_tx_bytes"] / len(valid))
                cpu.append(x["cpu_s"] * 1000 / len(valid))
            cpu_pct.append(x["cpu_percent_one_core"])
            rss_avg.append(x["rss_average"])
            rss_max.append(x["rss_peak"])
        output.update(requests_s=scaled(rates), requests_s_min=min(rates, default=None),
                      requests_s_max=max(rates, default=None), goodput_mib_s=scaled(goodput),
                      tx_bytes_per_verified=scaled(wire), cpu_ms_per_verified=scaled(cpu),
                      server_cpu_pct=scaled(cpu_pct), avg_rss_mib=scaled(rss_avg, 1 / 2**20),
                      highest_rss_mib=max(rss_max) / 2**20 if rss_max else None)
        yield output


def summarize_sustained(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["endpoint"]].append(row)
    for endpoint, cohort in sorted(groups.items()):
        counts = [len(r["response_us"]) for r in cohort]
        yield dict(endpoint=endpoint, trials=len(cohort), verified=sum(counts),
                   request_errors=sum(len(r["error_details"]) for r in cohort),
                   new_connections=sum(r["new_connections"] for r in cohort),
                   planned_rollovers=sum(r["planned_rollovers"] for r in cohort),
                   requests_s=scaled([n / r["window_s"] for n, r in zip(counts, cohort)]),
                   ttfb_p50_ms=scaled([n for r in cohort for n in r["ttfb_us"]], .001),
                   response_p50_ms=scaled([n for r in cohort for n in r["response_us"]], .001),
                   response_p95_ms=scaled([n for r in cohort for n in r["response_us"]], .001, .95),
                   response_p99_ms=scaled([n for r in cohort for n in r["response_us"]], .001, .99),
                   client_call_p50_ms=scaled([n for r in cohort for n in r["call_us"]], .001),
                   tx_bytes_per_verified=scaled([r["loopback_tx_bytes"] / n for n, r in zip(counts, cohort) if n]),
                   cpu_ms_per_verified=scaled([r["cpu_s"] * 1000 / n for n, r in zip(counts, cohort) if n]),
                   server_cpu_pct=scaled([r["cpu_percent_one_core"] for r in cohort]),
                   avg_rss_mib=scaled([r["rss_average"] for r in cohort], 1 / 2**20),
                   highest_rss_mib=max(r["rss_peak"] for r in cohort) / 2**20)


def summarize_startup(rows):
    groups = defaultdict(list)
    for row in rows:
        if not row["warmup"]:
            groups[row["name"]].append(row)
    for name, cohort in sorted(groups.items()):
        elapsed = [r["wall_s"] for r in cohort if r["verified"]]
        yield dict(name=name, measured=len(cohort), verified=len(elapsed), errors=len(cohort) - len(elapsed),
                   startup_p50_ms=scaled(elapsed, 1000), startup_p95_ms=scaled(elapsed, 1000, .95),
                   startup_p99_ms=scaled(elapsed, 1000, .99))


def netem_totals(records):
    """Aggregate successful egress and drop counters, excluding deliberate outages."""
    buckets = defaultdict(lambda: dict(dequeued_packets=0, dropped_packets=0))
    previous = None
    for row in records:
        qdisc = json.loads(row["qdisc"])[0]
        if row["workload"] != "recovery":
            loss = qdisc["options"].get("loss-random", {}).get("loss", 0)
            bucket = buckets[loss]
            same = previous and previous["handle"] == qdisc["handle"]
            for metric, field in (("dequeued_packets", "packets"), ("dropped_packets", "drops")):
                delta = qdisc[field] - previous[field] if same and qdisc[field] >= previous[field] else qdisc[field]
                bucket[metric] += delta
        previous = qdisc
    for loss, bucket in sorted(buckets.items()):
        seen = bucket["dequeued_packets"] + bucket["dropped_packets"]
        yield dict(configured_percent=100 * loss, **bucket,
                   observed_drop_percent=100 * bucket["dropped_packets"] / seen if seen else None)



def save_csv(path, rows):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def figures(where, loopback, network, bulk_loss):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matplotlib.rcParams.update({"font.family": "DejaVu Sans", "axes.spines.top": False,
                               "axes.spines.right": False, "font.size": 10, "svg.hashsalt": "qcs-020"})

    def save(fig, name):
        fig.tight_layout()
        path = where / f"{name}.svg"
        fig.savefig(path, metadata={"Date": None})
        path.write_text("\n".join(line.rstrip() for line in path.read_text().splitlines()) + "\n")
        plt.close(fig)

    rows = {(r["endpoint"], r["workload"], r["mode"]): r for r in loopback}
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1))
    for color, ep in zip(COLORS, EPS):
        sizes = (1, 64, 256, 1024, 4096, 8192)
        values = [rows.get((ep, f"{s}k.bin", "reused"), {}) for s in sizes]
        axes[0].plot(sizes, [r.get("response_p50_ms") for r in values], "o-", label=ep, color=color)
        axes[1].plot(sizes, [r.get("goodput_mib_s") for r in values], "o-", label=ep, color=color)
    for ax, ylabel, title in zip(axes, ("Median response time (ms)", "Verified payload goodput (MiB/s)"),
                                 ("Static downloads", "Sequential throughput")):
        ax.set(xscale="log", yscale="log", xlabel="File size (KiB)", ylabel=ylabel, title=title)
        ax.grid(which="major", alpha=.2)
    axes[1].legend(fontsize=8, ncols=2)
    save(fig, "loopback-static")

    fig, ax = plt.subplots(figsize=(9, 4.5))
    labels, headers, responses, finished, totals = [], [], [], [], []
    for ep, work in [("qcs", "php"), ("node-http", "php"), ("nginx-fpm", "php"), ("qcs", "node"),
                     ("node-http", "node-fresh"), ("node-http", "node")]:
        row = rows.get((ep, work, "reused"), {})
        if not row.get("response_p50_ms"):
            continue
        labels.append(f"{ep} / {work}")
        headers.append(row["ttfb_p50_ms"])
        responses.append(row["response_p50_ms"])
        finished.append(row["client_call_p50_ms"])
        totals.append(row["response_p95_ms"])
    for values, marker, label in [(headers, "o", "First byte P50"), (responses, "s", "Response P50"),
                                   (finished, "D", "Client call P50"), (totals, "|", "Response P95")]:
        ax.scatter(values, labels, marker=marker, label=label, s=55, alpha=.8)
    ax.set(xscale="log", xlabel="Time (ms)", title="Dynamic endpoints on loopback")
    ax.grid(axis="x", which="major", alpha=.25)
    ax.invert_yaxis()
    ax.legend(fontsize=8)
    save(fig, "loopback-dynamic")

    if not network:
        return
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1))
    for color, ep in zip(COLORS, EPS):
        for ax, mode in zip(axes, ("reused", "fresh")):
            data = sorted((r for r in network if (r["endpoint"], r["workload"], r["mode"]) == (ep, "data.json", mode)
                           and not r["loss_percent"] and not r["rate_mbit"]), key=lambda r: r["rtt_ms"])
            if data:
                ax.plot([r["rtt_ms"] for r in data], [r["response_p50_ms"] for r in data], "o-", label=ep, color=color)
                ax.set(xlabel="Configured RTT (ms)", ylabel="Median response time (ms)",
                       title="Established sequence" if mode == "reused" else "Fresh connections")
                ax.grid(alpha=.2)
    if axes[1].get_legend_handles_labels()[0]:
        axes[1].legend(fontsize=8)
    save(fig, "network-rtt")

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.1))
    for color, ep in zip(COLORS, EPS):
        data = sorted((r for r in network if r["endpoint"] == ep and r["workload"] == "1024k.bin"
                       and r["rate_mbit"]), key=lambda r: r["rate_mbit"])
        if data:
            axes[0].plot([r["rate_mbit"] for r in data], [r["goodput_mib_s"] for r in data],
                         "o-", label=ep, color=color)
        data = sorted((r for r in network if r["endpoint"] == ep and r["workload"] == "data.json"
                       and r["rtt_ms"] == 100 and r["mode"] == "fresh"), key=lambda r: r["loss_percent"])
        if data:
            axes[1].plot([r["loss_percent"] for r in data], [r["response_p95_ms"] for r in data],
                         "o-", label=ep, color=color)
    axes[0].set(xlabel="Configured aggregate link rate (Mbit/s)", ylabel="Verified payload goodput (MiB/s)",
                title="1 MiB, 25 ms RTT, zero configured loss")
    axes[1].set(xlabel="Configured packet loss (%)", ylabel="Response P95 (ms)", yscale="log",
                title="Fresh JSON at 100 ms RTT (six attempts per cell)")
    for ax in axes:
        ax.grid(alpha=.2)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(fontsize=8)
    save(fig, "network-rate-loss")

    if bulk_loss:
        fig, ax = plt.subplots(figsize=(8, 4.5))
        for color, ep in zip(COLORS, EPS):
            data = sorted((r for r in bulk_loss if r["endpoint"] == ep), key=lambda r: r["loss_percent"])
            if data:
                ax.plot([r["loss_percent"] for r in data], [r["goodput_mib_s"] for r in data],
                        "o-", label=ep, color=color)
        ax.set(xlabel="Configured packet loss (%)", ylabel="Verified payload goodput (MiB/s)", yscale="log",
               title="1 MiB transfers at 25 ms RTT with independent loss seeds")
        ax.grid(alpha=.2)
        ax.legend(fontsize=8, ncols=2)
        save(fig, "network-bulk-loss")



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    all_rows = {}
    for phase in ("loopback", "network", "gallery", "bulk-loss"):
        path = args.results / phase / "trials.jsonl"
        if path.exists() or Path(str(path) + ".gz").exists():
            rows = list(summarize(load(path)))
            if rows:
                save_csv(args.results / f"{phase}.csv", rows)
                all_rows[phase] = rows
        if phase in {"network", "bulk-loss"}:
            tc_path = args.results / phase / "netem.jsonl"
            if tc_path.exists() or Path(str(tc_path) + ".gz").exists():
                totals = list(netem_totals(load(tc_path)))
                (args.results / f"{phase}-drops.json").write_text(json.dumps(totals, indent=2) + "\n")
    sustained = args.results / "sustained" / "trials.jsonl.gz"
    if sustained.exists():
        save_csv(args.results / "sustained.csv", list(summarize_sustained(load(sustained.with_suffix("")))))
    runtime = args.results / "profile" / "runtime-startup.jsonl"
    if runtime.exists() or Path(str(runtime) + ".gz").exists():
        save_csv(args.results / "runtime-startup.csv", list(summarize_startup(load(runtime))))
    if "loopback" in all_rows:
        figures(args.results, all_rows["loopback"], all_rows.get("network"), all_rows.get("bulk-loss"))


if __name__ == "__main__":
    main()
