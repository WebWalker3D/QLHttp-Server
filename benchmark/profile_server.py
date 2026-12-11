# SPDX-License-Identifier: CPAL-1.0
"""Run the matching source server with process-CPU call profiling."""
import argparse
import cProfile
from pathlib import Path
import pstats
import signal
import sys
from time import process_time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from qcs.cli import main


def stop(*_):
    raise KeyboardInterrupt()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("output")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, stop)
    profiler = cProfile.Profile(timer=process_time)
    try:
        profiler.runcall(main, ["serve", "--config", args.config])
    finally:
        profiler.dump_stats(args.output + ".prof")
        with open(args.output + ".txt", "w") as text:
            pstats.Stats(profiler, stream=text).strip_dirs().sort_stats("time").print_stats(120)
