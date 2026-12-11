# SPDX-License-Identifier: CPAL-1.0
"""Summarize exclusive CPU time from the source-server and client call profiles."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import pstats


def group(filename, function):
    path = Path(filename)
    if path.parent.name == "quantum_leap":
        if path.name == "crypto.py":
            return "Quantum Leap crypto glue and shared guards"
        return "Quantum Leap transport and wire"
    if path.parent.name == "qcs":
        if path.name in {"site.py", "handlers.py"}:
            return "QCS file and handler Python"
        return "QCS application protocol and CLI"
    if any(token in function for token in ("aead", "X25519", "MLDSA", "MLKEM", "HKDF", "AESGCM")):
        return "Native crypto calls visible to CPython"
    if "_hashlib" in function or "posix.read" in function:
        return "Native hashing and POSIX reads"
    if any(token in function for token in ("socket", "recvfrom", "sendto", "select.poll", "select.select")):
        return "Socket and selector calls"
    return "Other interpreter and native calls"


def summary(path):
    stats = pstats.Stats(str(path))
    totals = defaultdict(float)
    timing = []
    for (filename, line, fn), (primitive_calls, calls, own, total, _) in stats.stats.items():
        bucket = group(filename, fn)
        totals[bucket] += own
        timing.append(dict(file=filename, line=line, function=fn, calls=calls, primitive_calls=primitive_calls,
                           exclusive_cpu_s=own, cumulative_cpu_s=total, group=bucket))
    return dict(total_cpu_s=stats.total_tt, groups_cpu_s=dict(totals),
                functions=sorted(timing, key=lambda row: row["exclusive_cpu_s"], reverse=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    args = parser.parse_args()
    result = {path.stem: summary(path) for path in sorted(args.profile.glob("*.prof"))}
    if not result:
        parser.error("no .prof artifacts found")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
