"""Offline entry point for the VeriSense AI recovery study. Python >=3.10, no pip install needed."""
from pathlib import Path
import argparse
import subprocess
import sys

root = Path(__file__).resolve().parent


def run(module, *args):
    subprocess.run([sys.executable, "-m", "benchmarks." + module, *map(str, args)],
                   cwd=root, check=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--full", action="store_true", help="Regenerate both complete experiments")
    ap.add_argument("--workers", default=1, type=int)
    args = ap.parse_args()
    if sys.version_info < (3, 10):
        ap.error("Use Python 3.10 or newer. The archived run used 3.12.16.")
    if args.full:
        out = root/"runs"/"reproduction"
        run("run_experiment", "--workers", args.workers, "--out", out)
        run("sweep", "--workers", args.workers, "--out", out/"sweep")
        run("verify", "--dir", out)
    else:
        run("verify")
        run("run_experiment", "--quick", "--out", root/"runs"/"quick")
        print("Quick run completed. For the paper results, run this script again with --full.")
